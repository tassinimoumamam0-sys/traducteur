"""Fournisseur générique compatible OpenAI Chat Completions.

Utilisé pour Ollama, LM Studio, vLLM, OpenAI, Groq, Mistral, OpenRouter, etc.
Le fournisseur reçoit un lot de fragments et doit renvoyer un objet JSON
`{id: traduction}` strictement complet.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.models import ProviderDescriptor
from app.providers.base import (
    ProviderCallOptions,
    TranslationIntegrityError,
    TranslationProvider,
    TranslationProviderError,
    TranslationUnit,
)

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)


def _extract_json_object(content: str) -> Any:
    text = content.strip()
    if text.startswith("```"):
        text = _FENCE_RE.sub("", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
    raise TranslationIntegrityError(
        "Le LLM n'a pas renvoyé un objet JSON exploitable pour ce lot."
    )


def build_system_prompt(options: ProviderCallOptions) -> str:
    target = "français" if options.target_lang.startswith("fr") else options.target_lang
    glossary_lines = []
    for entry in options.glossary:
        glossary_lines.append(f'- « {entry.source} » → « {entry.target} »')
    glossary_block = "\n".join(glossary_lines) if glossary_lines else "(aucun)"
    rules = [
        f"Tu es un moteur de traduction professionnelle vers le {target}.",
        "Traduis INTÉGRALEMENT et FIDÈLEMENT chaque valeur texte du JSON fourni.",
        "N'omet aucun mot, aucune phrase, aucune ponctuation. Ne résume pas. Ne paraphrase pas. N'explique rien.",
        "Ne fusionne pas deux clés, n'en invente pas, n'en supprime aucune : renvoie exactement les mêmes clés.",
        "Conserve strictement les jetons opaques de la forme {{TFFKEEP_xxxxxx_n}} : recopie-les caractère pour caractère, sans les traduire ni modifier les accolades.",
        "Conserve les retours à la ligne, les espaces significatifs et la ponctuation d'origine.",
        "Les identifiants, URL, e-mails et codes techniques ont déjà été remplacés par des jetons : ne les retraduis pas.",
        "Respecte strictement le glossaire imposé quand un terme source apparaît.",
        "Réponds uniquement par un objet JSON valide de la forme {\"0\": \"traduction\", \"1\": \"traduction\"}, sans texte autour ni balises Markdown.",
    ]
    if options.preserve_names:
        rules.append("Ne traduis pas les noms propres de personnes, lieux, marques et organisations.")
    if options.preserve_codes:
        rules.append("Ne traduis pas les codes, références, slug, noms de fichiers et identifiants techniques.")
    return "\n".join(rules) + "\n\nGlossaire obligatoire :\n" + glossary_block


def build_user_prompt(units: list[TranslationUnit], options: ProviderCallOptions) -> str:
    source = "détectée automatiquement" if options.source_lang == "auto" else options.source_lang
    payload = {unit.id: unit.text for unit in units}
    return (
        f"Langue source : {source}. Langue cible : {options.target_lang}.\n"
        f"Traduis toutes les valeurs du JSON suivant ({len(units)} fragments) :\n"
        + json.dumps(payload, ensure_ascii=False)
    )


class OpenAICompatibleProvider(TranslationProvider):
    def __init__(
        self,
        descriptor: ProviderDescriptor,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 120.0,
        json_mode: bool = True,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(descriptor)
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.json_mode = json_mode
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.extra_headers = extra_headers or {}
        self._client: httpx.AsyncClient | None = None

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.extra_headers)
        return headers

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=10.0),
                headers=self._headers(),
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _post_completion(self, payload: dict[str, Any]) -> dict[str, Any]:
        client = self._get_client()
        try:
            response = await client.post(f"{self.base_url}/chat/completions", json=payload)
        except httpx.TimeoutException as exc:
            raise TranslationProviderError(
                f"{self.descriptor.label} n'a pas répondu dans le délai imparti ({self.timeout:.0f} s).",
                retryable=True,
                code="timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise TranslationProviderError(
                f"Impossible de joindre {self.descriptor.label} ({self.base_url}) : {exc}",
                retryable=True,
                code="network",
            ) from exc
        return self._validate_response(response)

    def _validate_response(self, response: httpx.Response) -> dict[str, Any]:
        if response.status_code in (401, 403):
            raise TranslationProviderError(
                f"{self.descriptor.label} a refusé l'authentification (HTTP {response.status_code}). "
                "Vérifiez la clé API ou la configuration du fournisseur.",
                retryable=False,
                code="auth",
            )
        if response.status_code == 404:
            raise TranslationProviderError(
                f"Endpoint ou modèle introuvable chez {self.descriptor.label} (HTTP 404). "
                f"Modèle demandé : {self.model}. Vérifiez l'URL de base et le nom du modèle.",
                retryable=False,
                code="not_found",
            )
        if response.status_code == 429 or response.status_code >= 500:
            raise TranslationProviderError(
                f"{self.descriptor.label} est temporairement indisponible (HTTP {response.status_code}).",
                retryable=True,
                code="http_retryable",
            )
        if response.status_code >= 400:
            detail = response.text[:500]
            raise TranslationProviderError(
                f"{self.descriptor.label} a rejeté la requête (HTTP {response.status_code}) : {detail}",
                retryable=False,
                code="http_client",
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise TranslationProviderError(
                f"Réponse JSON invalide de {self.descriptor.label}.", retryable=True, code="bad_json"
            ) from exc
        if not isinstance(data, dict) or not data.get("choices"):
            message = ""
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                message = str(data["error"].get("message", ""))[:300]
            raise TranslationProviderError(
                f"Réponse inattendue de {self.descriptor.label} : {message or 'aucun choix retourné'}",
                retryable=True,
                code="bad_response",
            )
        return data

    async def translate(
        self,
        units: list[TranslationUnit] | tuple[TranslationUnit, ...],
        options: ProviderCallOptions,
    ) -> dict[str, str]:
        messages = [
            {"role": "system", "content": build_system_prompt(options)},
            {"role": "user", "content": build_user_prompt(list(units), options)},
        ]
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        if self.json_mode:
            payload["response_format"] = {"type": "json_object"}

        try:
            data = await self._post_completion(payload)
        except TranslationProviderError as exc:
            # Certains serveurs compatibles n'implémentent pas response_format.
            if exc.code == "http_client" and self.json_mode:
                fallback = {k: v for k, v in payload.items() if k != "response_format"}
                data = await self._post_completion(fallback)
            else:
                raise

        try:
            message = data["choices"][0]["message"]
            content = message.get("content", "")
        except (KeyError, IndexError, TypeError) as exc:
            raise TranslationProviderError(
                f"Structure de réponse inattendue de {self.descriptor.label}.",
                retryable=True,
                code="bad_response",
            ) from exc

        if isinstance(content, list):
            content = "".join(
                str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content
            )
        if not isinstance(content, str) or not content.strip():
            raise TranslationIntegrityError("Le LLM a renvoyé une réponse vide.")

        parsed = _extract_json_object(content)
        if isinstance(parsed, dict) and "translations" in parsed and isinstance(parsed["translations"], dict):
            parsed = parsed["translations"]
        if not isinstance(parsed, dict):
            raise TranslationIntegrityError("Le LLM n'a pas renvoyé un objet clé → traduction.")

        expected = {unit.id for unit in units}
        received = {str(key) for key in parsed.keys()}
        missing = expected - received
        extra = received - expected
        if missing or extra:
            raise TranslationIntegrityError(
                "Le LLM a renvoyé des clés non conformes au lot "
                f"({len(missing)} manquante(s), {len(extra)} superflue(s))."
            )
        result: dict[str, str] = {}
        for key, value in parsed.items():
            if not isinstance(value, str):
                raise TranslationIntegrityError(
                    f"Le LLM a renvoyé une valeur non textuelle pour le fragment {key}."
                )
            result[str(key)] = value
        return result

    async def health(self) -> tuple[bool, str]:
        try:
            response = await self._get_client().get(
                f"{self.base_url}/models",
                headers=self._headers(),
                timeout=2.5,
            )
            if response.status_code in (401, 403):
                return False, "Clé API refusée ou manquante."
            if response.status_code == 404:
                if self.descriptor.id in {"openai", "ollama"}:
                    return False, "Endpoint /models introuvable : vérifiez l'URL de base."
                return True, "Endpoint configuré (vérification de /models indisponible)."
            if response.status_code >= 400:
                return False, f"Serveur en erreur HTTP {response.status_code}."
            try:
                ids = [str(item.get("id", "")) for item in response.json().get("data", [])]
            except (ValueError, AttributeError):
                ids = []
            if self.model not in ids:
                if self.descriptor.id == "ollama":
                    # Ollama répond même quand aucun modèle n'est tiré : une liste
                    # vide signifie que le modèle configuré est absent.
                    return False, f"Modèle « {self.model} » absent. Exécutez : ollama pull {self.model}"
                if ids:
                    return False, f"Modèle « {self.model} » absent de la liste du fournisseur."
            return True, f"Modèle « {self.model} » prêt."
        except httpx.HTTPError:
            if self.descriptor.id == "ollama":
                return False, "Ollama n'est pas démarré sur cette machine (http://127.0.0.1:11434)."
            return False, f"Injoignable : {self.base_url}"
