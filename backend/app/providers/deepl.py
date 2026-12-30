"""Fournisseur DeepL (clé BYOK optionnelle)."""

from __future__ import annotations

import httpx

from app.models import ProviderDescriptor
from app.providers.base import (
    ProviderCallOptions,
    TranslationProvider,
    TranslationProviderError,
    TranslationUnit,
)

_MAX_REQUEST_CHARS = 25000


class DeepLProvider(TranslationProvider):
    def __init__(self, base_url: str, api_key: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None
        super().__init__(
            ProviderDescriptor(
                id="deepl",
                label="DeepL (clé BYOK)",
                description=(
                    "API DeepL officielle avec votre propre clé (offre gratuite ou payante). "
                    "La clé reste côté serveur et n'est jamais exposée au navigateur."
                ),
                kind="machine",
                is_local=False,
                requires_key=True,
                detail="Clé configurée côté serveur",
            )
        )

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=10.0),
                headers={
                    "Authorization": f"DeepL-Auth-Key {self.api_key}",
                    "Content-Type": "application/json",
                },
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def translate(
        self,
        units: list[TranslationUnit] | tuple[TranslationUnit, ...],
        options: ProviderCallOptions,
    ) -> dict[str, str]:
        client = self._get_client()
        output: dict[str, str] = {}
        batches: list[list[TranslationUnit]] = []
        current: list[TranslationUnit] = []
        chars = 0
        for unit in units:
            if current and chars + len(unit.text) > _MAX_REQUEST_CHARS:
                batches.append(current)
                current, chars = [], 0
            current.append(unit)
            chars += len(unit.text)
        if current:
            batches.append(current)

        for batch in batches:
            payload: dict[str, object] = {
                "text": [unit.text for unit in batch],
                "target_lang": "FR",
                "preserve_formatting": True,
            }
            if options.source_lang != "auto":
                payload["source_lang"] = options.source_lang.split("-")[0].upper()
            try:
                response = await client.post(f"{self.base_url}/v2/translate", json=payload)
            except httpx.TimeoutException as exc:
                raise TranslationProviderError(
                    "DeepL n'a pas répondu dans le délai imparti.", retryable=True, code="timeout"
                ) from exc
            except httpx.HTTPError as exc:
                raise TranslationProviderError(
                    f"Impossible de joindre DeepL : {exc}", retryable=True, code="network"
                ) from exc

            if response.status_code in (401, 403):
                raise TranslationProviderError(
                    "DeepL a refusé la clé API.", retryable=False, code="auth"
                )
            if response.status_code == 456:
                raise TranslationProviderError(
                    "Quota DeepL atteint pour cette clé.", retryable=False, code="quota"
                )
            if response.status_code == 429 or response.status_code >= 500:
                raise TranslationProviderError(
                    f"DeepL est temporairement indisponible (HTTP {response.status_code}).",
                    retryable=True,
                    code="http_retryable",
                )
            if response.status_code >= 400:
                raise TranslationProviderError(
                    f"DeepL a rejeté la requête (HTTP {response.status_code}) : {response.text[:300]}",
                    retryable=False,
                    code="http_client",
                )
            try:
                data = response.json()
                translations = data["translations"]
            except (ValueError, KeyError, TypeError) as exc:
                raise TranslationProviderError(
                    "Réponse DeepL invalide.", retryable=True, code="bad_response"
                ) from exc
            if len(translations) != len(batch):
                raise TranslationProviderError(
                    "DeepL n'a pas renvoyé une traduction pour chaque fragment.",
                    retryable=True,
                    code="incomplete",
                )
            for unit, item in zip(batch, translations):
                output[unit.id] = str(item.get("text", ""))
        return output

    async def health(self) -> tuple[bool, str]:
        return True, "Clé DeepL configurée côté serveur."
