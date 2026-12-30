"""Fournisseur LibreTranslate (auto-hébergeable, sans clé obligatoire)."""

from __future__ import annotations

import httpx

from app.models import ProviderDescriptor
from app.providers.base import (
    ProviderCallOptions,
    TranslationProvider,
    TranslationProviderError,
    TranslationUnit,
)

_MAX_REQUEST_CHARS = 3500  # limite technique de découpage des requêtes HTTP


def _micro_batches(units: list[TranslationUnit], max_chars: int = _MAX_REQUEST_CHARS) -> list[list[TranslationUnit]]:
    batches: list[list[TranslationUnit]] = []
    current: list[TranslationUnit] = []
    current_chars = 0
    for unit in units:
        size = len(unit.text)
        if current and current_chars + size > max_chars:
            batches.append(current)
            current = []
            current_chars = 0
        current.append(unit)
        current_chars += size
    if current:
        batches.append(current)
    return batches


class LibreTranslateProvider(TranslationProvider):
    def __init__(self, base_url: str, api_key: str = "", timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        super().__init__(
            ProviderDescriptor(
                id="libretranslate",
                label="LibreTranslate (local / auto-hébergé)",
                description=(
                    "Moteur de traduction automatique libre, à héberger vous-même "
                    "(Docker) ou à pointer vers une instance existante. Sans clé par défaut."
                ),
                kind="machine",
                is_local=True,
                requires_key=False,
                detail=self.base_url,
            )
        )
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=10.0),
                headers={"Accept": "application/json"},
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
        source = "auto" if options.source_lang == "auto" else options.source_lang.split("-")[0]
        for batch in _micro_batches(list(units)):
            payload: dict[str, object] = {
                "q": [unit.text for unit in batch],
                "source": source,
                "target": options.target_lang.split("-")[0] or "fr",
                "format": "text",
            }
            if self.api_key:
                payload["api_key"] = self.api_key
            try:
                response = await client.post(f"{self.base_url}/translate", json=payload)
            except httpx.TimeoutException as exc:
                raise TranslationProviderError(
                    "LibreTranslate n'a pas répondu dans le délai imparti.", retryable=True, code="timeout"
                ) from exc
            except httpx.HTTPError as exc:
                raise TranslationProviderError(
                    f"Impossible de joindre LibreTranslate ({self.base_url}) : {exc}",
                    retryable=True,
                    code="network",
                ) from exc

            if response.status_code in (401, 403):
                raise TranslationProviderError(
                    "LibreTranslate a refusé la requête (clé API manquante ou invalide).",
                    retryable=False,
                    code="auth",
                )
            if response.status_code == 429 or response.status_code >= 500:
                raise TranslationProviderError(
                    f"LibreTranslate est temporairement indisponible (HTTP {response.status_code}).",
                    retryable=True,
                    code="http_retryable",
                )
            if response.status_code >= 400:
                detail = response.text[:300]
                raise TranslationProviderError(
                    f"LibreTranslate a rejeté la requête (HTTP {response.status_code}) : {detail}",
                    retryable=False,
                    code="http_client",
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise TranslationProviderError(
                    "Réponse JSON invalide de LibreTranslate.", retryable=True, code="bad_json"
                ) from exc

            translated = data.get("translatedText")
            if isinstance(translated, str):
                translated = [translated]
            if not isinstance(translated, list) or len(translated) != len(batch):
                raise TranslationProviderError(
                    "LibreTranslate n'a pas renvoyé une traduction pour chaque fragment.",
                    retryable=True,
                    code="incomplete",
                )
            for unit, text in zip(batch, translated):
                output[unit.id] = str(text)
        return output

    async def health(self) -> tuple[bool, str]:
        try:
            response = await self._get_client().get(f"{self.base_url}/languages", timeout=2.5)
            if response.status_code < 400:
                return True, f"Instance joignable : {self.base_url}"
            return False, f"Instance joignable mais en erreur HTTP {response.status_code}"
        except httpx.HTTPError:
            return False, (
                f"Injoignable sur {self.base_url}. Lancez LibreTranslate ou renseignez LIBRETRANSLATE_URL."
            )
