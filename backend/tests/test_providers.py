from __future__ import annotations

import json

import httpx
import pytest

from app.config import Settings
from app.models import GlossaryEntry, ProviderDescriptor
from app.providers.base import (
    ProviderCallOptions,
    TranslationIntegrityError,
    TranslationProviderError,
    TranslationUnit,
)
from app.providers.demo import DemoProvider
from app.providers.libretranslate import _micro_batches
from app.providers.openai_compat import (
    OpenAICompatibleProvider,
    _extract_json_object,
    build_system_prompt,
    build_user_prompt,
)
from app.providers.registry import ProviderRegistry
from tests.helpers import FakeProvider


def _openai_provider(**overrides) -> OpenAICompatibleProvider:
    kwargs = dict(
        descriptor=ProviderDescriptor(
            id="openai_compat",
            label="Test LLM",
            description="",
            kind="llm",
            is_local=True,
            requires_key=False,
            model="test-model",
        ),
        base_url="http://127.0.0.1:9/v1",
        api_key="",
        model="test-model",
        timeout=5.0,
        json_mode=True,
        max_tokens=1024,
        temperature=0.0,
    )
    kwargs.update(overrides)
    return OpenAICompatibleProvider(**kwargs)


def _completion(content: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


@pytest.mark.asyncio
async def test_demo_provider_translates_lexicon_and_keeps_tokens():
    provider = DemoProvider()
    units = [
        TranslationUnit(id="0", text="Hello world. This is a faithful book."),
        TranslationUnit(id="1", text="The code {{TFFKEEP_abc_0}} works with PDF files."),
    ]
    result = await provider.translate(units, ProviderCallOptions())
    assert set(result) == {"0", "1"}
    assert "Bonjour" in result["0"] and "monde" in result["0"]
    assert "fidèle" in result["0"] and "livre" in result["0"]
    assert "{{TFFKEEP_abc_0}}" in result["1"]
    assert await provider.health()
    assert provider.descriptor.is_demo is True


def test_extract_json_object_accepts_fences_and_prose():
    assert _extract_json_object('```json\n{"0": "Bonjour"}\n```') == {"0": "Bonjour"}
    assert _extract_json_object('Voici le résultat : {"0": "Bonjour", "1": "Monde"} fin') == {
        "0": "Bonjour",
        "1": "Monde",
    }
    with pytest.raises(TranslationIntegrityError):
        _extract_json_object("Pas de JSON ici")


def test_prompts_include_rules_and_glossary():
    options = ProviderCallOptions(
        source_lang="en",
        target_lang="fr",
        preserve_names=True,
        preserve_codes=True,
        glossary=(GlossaryEntry(source="cloud", target="nuage"),),
    )
    system = build_system_prompt(options)
    assert "TFFKEEP" in system
    assert "nuage" in system
    assert "N'omet aucun mot" in system
    user = build_user_prompt([TranslationUnit(id="0", text="Hello")], options)
    assert '"0": "Hello"' in user
    assert "fr" in user


@pytest.mark.asyncio
async def test_openai_compat_translate_parses_and_sends_expected_payload():
    provider = _openai_provider()
    captured: list[dict] = []

    async def fake_post(payload):
        captured.append(payload)
        return _completion(json.dumps({"0": "Bonjour", "1": "Monde"}))

    provider._post_completion = fake_post  # type: ignore[method-assign]
    options = ProviderCallOptions(source_lang="en", target_lang="fr")
    result = await provider.translate(
        [TranslationUnit(id="0", text="Hello"), TranslationUnit(id="1", text="World")],
        options,
    )
    assert result == {"0": "Bonjour", "1": "Monde"}
    assert len(captured) == 1
    payload = captured[0]
    assert payload["model"] == "test-model"
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["messages"][0]["role"] == "system"


@pytest.mark.asyncio
async def test_openai_compat_accepts_translations_wrapper():
    provider = _openai_provider()
    provider._post_completion = lambda payload: _async_return(  # type: ignore[method-assign]
        _completion(json.dumps({"translations": {"0": "Bonjour"}}))
    )
    result = await provider.translate([TranslationUnit(id="0", text="Hello")], ProviderCallOptions())
    assert result == {"0": "Bonjour"}


async def _async_return(value):
    return value


@pytest.mark.asyncio
async def test_openai_compat_rejects_missing_or_extra_keys():
    provider = _openai_provider()
    provider._post_completion = lambda payload: _async_return(_completion(json.dumps({"0": "Bonjour"})))  # type: ignore[method-assign]
    with pytest.raises(TranslationIntegrityError) as excinfo:
        await provider.translate(
            [TranslationUnit(id="0", text="Hello"), TranslationUnit(id="1", text="World")],
            ProviderCallOptions(),
        )
    assert excinfo.value.retryable is True
    assert "manquante" in excinfo.value.message

    provider._post_completion = lambda payload: _async_return(  # type: ignore[method-assign]
        _completion(json.dumps({"0": "Bonjour", "1": "Monde", "2": "Trop"}))
    )
    with pytest.raises(TranslationIntegrityError):
        await provider.translate(
            [TranslationUnit(id="0", text="Hello"), TranslationUnit(id="1", text="World")],
            ProviderCallOptions(),
        )


@pytest.mark.asyncio
async def test_openai_compat_rejects_non_string_value_and_empty_output():
    provider = _openai_provider()
    provider._post_completion = lambda payload: _async_return(_completion(json.dumps({"0": 42})))  # type: ignore[method-assign]
    with pytest.raises(TranslationIntegrityError):
        await provider.translate([TranslationUnit(id="0", text="Hello")], ProviderCallOptions())

    provider._post_completion = lambda payload: _async_return(_completion("   "))  # type: ignore[method-assign]
    with pytest.raises(TranslationIntegrityError):
        await provider.translate([TranslationUnit(id="0", text="Hello")], ProviderCallOptions())


@pytest.mark.asyncio
async def test_openai_compat_falls_back_without_response_format():
    provider = _openai_provider()
    payloads: list[dict] = []

    async def fake_post(payload):
        payloads.append(payload)
        if "response_format" in payload:
            raise TranslationProviderError("response_format non supporté", retryable=False, code="http_client")
        return _completion(json.dumps({"0": "Bonjour"}))

    provider._post_completion = fake_post  # type: ignore[method-assign]
    result = await provider.translate([TranslationUnit(id="0", text="Hello")], ProviderCallOptions())
    assert result == {"0": "Bonjour"}
    assert len(payloads) == 2
    assert "response_format" not in payloads[1]


@pytest.mark.asyncio
async def test_openai_compat_does_not_retry_non_json_mode_errors():
    provider = _openai_provider()
    calls = 0

    async def fake_post(payload):
        nonlocal calls
        calls += 1
        raise TranslationProviderError("Clé refusée", retryable=False, code="auth")

    provider._post_completion = fake_post  # type: ignore[method-assign]
    with pytest.raises(TranslationProviderError) as excinfo:
        await provider.translate([TranslationUnit(id="0", text="Hello")], ProviderCallOptions())
    assert excinfo.value.retryable is False
    assert calls == 1

    # Une erreur HTTP 400 (code http_client) déclenche un unique nouvel essai sans response_format.
    calls = 0

    async def fake_post_400(payload):
        nonlocal calls
        calls += 1
        if "response_format" in payload:
            raise TranslationProviderError("response_format non supporté", retryable=False, code="http_client")
        return _completion(json.dumps({"0": "Bonjour"}))

    provider._post_completion = fake_post_400  # type: ignore[method-assign]
    result = await provider.translate([TranslationUnit(id="0", text="Hello")], ProviderCallOptions())
    assert result == {"0": "Bonjour"}
    assert calls == 2


def _response(status_code: int, body: str = "") -> httpx.Response:
    return httpx.Response(status_code, text=body, request=httpx.Request("POST", "http://test.local/v1/chat/completions"))


def test_openai_compat_validate_response_maps_http_errors():
    provider = _openai_provider()
    with pytest.raises(TranslationProviderError) as exc:
        provider._validate_response(_response(401))
    assert exc.value.code == "auth" and exc.value.retryable is False

    with pytest.raises(TranslationProviderError) as exc:
        provider._validate_response(_response(404))
    assert exc.value.code == "not_found" and exc.value.retryable is False

    with pytest.raises(TranslationProviderError) as exc:
        provider._validate_response(_response(429))
    assert exc.value.retryable is True

    with pytest.raises(TranslationProviderError) as exc:
        provider._validate_response(_response(503))
    assert exc.value.retryable is True

    with pytest.raises(TranslationProviderError) as exc:
        provider._validate_response(_response(400, "requête invalide"))
    assert exc.value.code == "http_client" and exc.value.retryable is False

    with pytest.raises(TranslationProviderError) as exc:
        provider._validate_response(_response(200, "not json"))
    assert exc.value.code == "bad_json" and exc.value.retryable is True

    with pytest.raises(TranslationProviderError) as exc:
        provider._validate_response(_response(200, json.dumps({"error": {"message": "modèle absent"}})))
    assert exc.value.code == "bad_response"


@pytest.mark.asyncio
async def test_openai_compat_health_requires_pulled_ollama_model():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"object": "list", "data": []}, request=request)

    transport = httpx.MockTransport(handler)
    descriptor = ProviderDescriptor(
        id="ollama",
        label="Ollama (LLM local)",
        description="",
        kind="llm",
        is_local=True,
        requires_key=False,
        model="qwen2.5:7b-instruct",
    )
    provider = _openai_provider(descriptor=descriptor, model="qwen2.5:7b-instruct")
    provider._client = httpx.AsyncClient(transport=transport)
    available, detail = await provider.health()
    await provider.aclose()
    assert available is False
    assert "ollama pull qwen2.5:7b-instruct" in detail

    # Un endpoint compatible qui ne liste pas ses modèles (liste vide) reste toléré.
    other = _openai_provider()
    other._client = httpx.AsyncClient(transport=transport)
    available, _ = await other.health()
    await other.aclose()
    assert available is True

    # Liste non vide sans le modèle configuré : indisponible pour tous.
    def handler_with_other(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "autre-modele"}]}, request=request)

    checked = _openai_provider()
    checked._client = httpx.AsyncClient(transport=httpx.MockTransport(handler_with_other))
    available, detail = await checked.health()
    await checked.aclose()
    assert available is False
    assert "absent" in detail


def test_libretranslate_micro_batches_respect_character_budget():
    units = [TranslationUnit(id=str(i), text="x" * 1000) for i in range(8)]
    batches = _micro_batches(units, max_chars=3500)
    assert [len(b) for b in batches] == [3, 3, 2]
    assert [u.id for b in batches for u in b] == [str(i) for i in range(8)]
    # Un fragment plus grand que la limite reste seul dans son lot (jamais perdu).
    big = [TranslationUnit(id="big", text="y" * 5000), TranslationUnit(id="s", text="ok")]
    batches = _micro_batches(big, max_chars=3500)
    assert [[u.id for u in b] for b in batches] == [["big"], ["s"]]


@pytest.mark.asyncio
async def test_registry_resolves_demo_and_unknown():
    settings = Settings(
        data_dir=Settings().data_dir,
        ollama_base_url="http://127.0.0.1:9/v1",
        libretranslate_url="http://127.0.0.1:9",
        auto_order=["demo"],
    )
    registry = ProviderRegistry(settings)
    fake = FakeProvider("fake_test")
    registry.register(fake)
    provider = await registry.resolve("demo")
    assert isinstance(provider, DemoProvider)
    assert await registry.resolve("auto") is provider or (await registry.resolve("auto")).id == "demo"
    assert await registry.resolve("fake_test") is fake

    with pytest.raises(TranslationProviderError) as excinfo:
        await registry.resolve("inconnu")
    assert excinfo.value.code == "provider_unknown"
    assert excinfo.value.retryable is False

    ids = registry.ids()
    assert ids.index("demo") < ids.index("fake_test")
    await registry.aclose()


@pytest.mark.asyncio
async def test_registry_config_never_exposes_api_keys():
    settings = Settings(
        data_dir=Settings().data_dir,
        openai_api_key="sk-test-secret-openai",
        openai_base_url="https://api.openai.com/v1",
        openai_model="gpt-test",
        deepl_api_key="deepl-secret-key",
        ollama_base_url="http://127.0.0.1:9/v1",
        libretranslate_url="http://127.0.0.1:9",
    )
    registry = ProviderRegistry(settings)
    descriptors = await registry.describe_all()
    ids = [d.id for d in descriptors]
    assert {"ollama", "libretranslate", "openai", "deepl", "demo"} <= set(ids)
    payload = json.dumps([d.public_dict() for d in descriptors], ensure_ascii=False)
    assert "sk-test-secret-openai" not in payload
    assert "deepl-secret-key" not in payload
    openai_desc = next(d for d in descriptors if d.id == "openai")
    assert openai_desc.requires_key is True
    assert openai_desc.available is False  # aucun serveur sur 127.0.0.1:9 / clé invalide
    await registry.aclose()
