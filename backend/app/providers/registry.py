"""Registre des fournisseurs et sélection automatique."""

from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from app.config import Settings
from app.models import ProviderDescriptor
from app.providers.base import TranslationProvider, TranslationProviderError
from app.providers.deepl import DeepLProvider
from app.providers.demo import DemoProvider
from app.providers.libretranslate import LibreTranslateProvider
from app.providers.openai_compat import OpenAICompatibleProvider


def _is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"} or host.startswith(
        ("192.168.", "10.", "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31.")
    )


class ProviderRegistry:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._providers: dict[str, TranslationProvider] = {}
        self._build()

    def _build(self) -> None:
        s = self.settings
        self._providers["demo"] = DemoProvider()

        self._providers["ollama"] = OpenAICompatibleProvider(
            ProviderDescriptor(
                id="ollama",
                label="Ollama (LLM local)",
                description=(
                    "LLM exécuté sur votre machine via Ollama, sans clé ni frais d'API. "
                    "Nécessite qu'Ollama tourne et que le modèle soit téléchargé."
                ),
                kind="llm",
                is_local=True,
                requires_key=False,
                model=s.ollama_model,
                detail=f"{s.ollama_base_url} · modèle {s.ollama_model}",
            ),
            base_url=s.ollama_base_url,
            api_key="",
            model=s.ollama_model,
            timeout=s.provider_timeout_seconds,
            json_mode=s.llm_json_mode,
            max_tokens=s.llm_max_tokens,
            temperature=s.llm_temperature,
        )

        self._providers["libretranslate"] = LibreTranslateProvider(
            base_url=s.libretranslate_url,
            api_key=s.libretranslate_api_key,
            timeout=s.provider_timeout_seconds,
        )

        if s.openai_api_key:
            self._providers["openai"] = OpenAICompatibleProvider(
                ProviderDescriptor(
                    id="openai",
                    label="OpenAI (clé BYOK)",
                    description=(
                        "API OpenAI avec votre propre clé, stockée uniquement dans la "
                        "configuration serveur (jamais envoyée au navigateur)."
                    ),
                    kind="llm",
                    is_local=False,
                    requires_key=True,
                    model=s.openai_model,
                    detail=f"Modèle {s.openai_model}",
                ),
                base_url=s.openai_base_url,
                api_key=s.openai_api_key,
                model=s.openai_model,
                timeout=s.provider_timeout_seconds,
                json_mode=s.llm_json_mode,
                max_tokens=s.llm_max_tokens,
                temperature=s.llm_temperature,
            )

        if s.openai_compat_base_url and s.openai_compat_model:
            local = _is_local_url(s.openai_compat_base_url)
            self._providers["openai_compat"] = OpenAICompatibleProvider(
                ProviderDescriptor(
                    id="openai_compat",
                    label=s.openai_compat_label or "LLM compatible OpenAI",
                    description=(
                        "Endpoint compatible OpenAI Chat Completions (LM Studio, vLLM, Groq, "
                        "Mistral, OpenRouter…), configuré côté serveur."
                    ),
                    kind="llm",
                    is_local=local,
                    requires_key=not local,
                    model=s.openai_compat_model,
                    detail=f"{s.openai_compat_base_url} · modèle {s.openai_compat_model}",
                ),
                base_url=s.openai_compat_base_url,
                api_key=s.openai_compat_api_key,
                model=s.openai_compat_model,
                timeout=s.provider_timeout_seconds,
                json_mode=s.llm_json_mode,
                max_tokens=s.llm_max_tokens,
                temperature=s.llm_temperature,
            )

        if s.deepl_api_key:
            self._providers["deepl"] = DeepLProvider(
                base_url=s.deepl_base_url,
                api_key=s.deepl_api_key,
                timeout=s.provider_timeout_seconds,
            )

    def register(self, provider: TranslationProvider) -> None:
        """Enregistre un fournisseur supplémentaire (tests, intégrations)."""
        self._providers[provider.id] = provider

    def ids(self) -> list[str]:
        order = ["ollama", "libretranslate", "openai", "openai_compat", "deepl", "demo"]
        known = [pid for pid in order if pid in self._providers]
        extras = sorted(pid for pid in self._providers if pid not in order)
        return known + extras

    def get_instance(self, provider_id: str) -> TranslationProvider:
        provider = self._providers.get(provider_id)
        if provider is None:
            raise TranslationProviderError(
                f"Fournisseur inconnu : « {provider_id} ».",
                retryable=False,
                code="provider_unknown",
            )
        return provider

    async def resolve(self, requested: str = "auto") -> TranslationProvider:
        """Résout « auto » vers le premier fournisseur disponible."""
        requested = (requested or "auto").strip().lower()
        if requested != "auto":
            provider = self.get_instance(requested)
            available, detail = await provider.health()
            if not available:
                raise TranslationProviderError(
                    f"Le fournisseur « {provider.descriptor.label} » n'est pas disponible : {detail}",
                    retryable=False,
                    code="provider_unavailable",
                )
            return provider

        for candidate in self.settings.auto_order:
            provider = self._providers.get(candidate)
            if provider is None:
                continue
            try:
                available, _ = await asyncio.wait_for(provider.health(), timeout=3.0)
            except (asyncio.TimeoutError, Exception):
                available = False
            if available:
                return provider
        return self._providers["demo"]

    async def describe_all(self) -> list[ProviderDescriptor]:
        async def describe(provider: TranslationProvider) -> ProviderDescriptor:
            try:
                available, detail = await asyncio.wait_for(provider.health(), timeout=3.0)
            except Exception:
                available, detail = False, "Vérification de disponibilité impossible."
            update: dict[str, object] = {"available": available, "detail": detail or provider.descriptor.detail}
            return provider.descriptor.model_copy(update=update)

        providers = [self._providers[pid] for pid in self.ids()]
        return list(await asyncio.gather(*(describe(p) for p in providers)))

    async def aclose(self) -> None:
        await asyncio.gather(*(p.aclose() for p in self._providers.values()), return_exceptions=True)
