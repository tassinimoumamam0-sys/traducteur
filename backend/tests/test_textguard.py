from __future__ import annotations

import pytest

from app.core.textguard import (
    ProtectedText,
    TextIntegrityError,
    parse_glossary_lines,
    protect_text,
    restore_text,
)
from app.models import GlossaryEntry


def test_protect_codes_urls_emails_and_acronyms_roundtrip():
    text = (
        "Visit https://example.com/docs/v2 or write to support@example.org about "
        "the HTTP/2 migration, release v1.2.3, config_file.yaml and file report.pdf. "
        "The ACME team uses %s and {{user.name}}."
    )
    guarded = protect_text(text, preserve_names=True, preserve_codes=True, token_prefix="test")
    assert guarded.tokens
    for raw in ("https://example.com/docs/v2", "support@example.org", "HTTP/2", "v1.2.3", "config_file.yaml", "report.pdf", "ACME", "%s", "{{user.name}}"):
        assert raw not in guarded.protected, raw
        assert raw in guarded.tokens.values(), raw
    # Une traduction « identité » restitue exactement le texte d'origine.
    assert restore_text(guarded.protected, guarded) == text


def test_protected_tokens_are_stable_for_same_prefix():
    text = "Hello HTTP/2 world."
    a = protect_text(text, token_prefix="fixed")
    b = protect_text(text, token_prefix="fixed7")
    assert any(token.startswith("{{TFFKEEP_fixed_") for token in a.tokens)
    assert all(not token.startswith("{{TFFKEEP_fixed7_") for token in a.tokens)
    assert set(a.tokens) != set(b.tokens)


def test_restore_reports_missing_token():
    guarded = protect_text("See https://example.com now.", token_prefix="abc")
    token = next(iter(guarded.tokens))
    translated = f"Voir {token} maintenant."
    assert restore_text(translated, guarded) == "Voir https://example.com maintenant."
    with pytest.raises(TextIntegrityError) as excinfo:
        restore_text("Voir maintenant.", guarded)
    assert "perdu" in str(excinfo.value)


def test_restore_reports_duplicated_token():
    guarded = protect_text("Version v2.1 is out.", token_prefix="dup")
    token = next(iter(guarded.tokens))
    with pytest.raises(TextIntegrityError) as excinfo:
        restore_text(f"Version {token} et {token} est sortie.", guarded)
    assert "dupliqué" in str(excinfo.value)


def test_restore_without_tokens_only_strips():
    guarded = ProtectedText(protected="Hello world.", tokens={})
    assert restore_text("  Bonjour le monde.  ", guarded) == "Bonjour le monde."
    assert guarded.token_regex() is None


def test_glossary_is_imposed_and_overrides_names():
    glossary = [
        GlossaryEntry(source="neural network", target="réseau de neurones"),
        GlossaryEntry(source="The Old Book", target="Le Vieux Livre"),
    ]
    text = "The Old Book explains how a neural network learns, while any other neural network evolves."
    guarded = protect_text(text, glossary=glossary, token_prefix="gl")
    # Le glossaire est prioritaire sur les noms propres et respecte les limites de mots.
    assert "neural" not in guarded.protected
    assert "The Old Book" not in guarded.protected
    assert sorted(guarded.tokens.values()) == [
        "Le Vieux Livre",
        "réseau de neurones",
        "réseau de neurones",
    ]
    translated = "Ce livre explique comment un réseau apprend, tandis qu'un autre réseau évolue. " + " ".join(
        guarded.tokens
    )
    restored = restore_text(translated, guarded)
    assert "Le Vieux Livre" in restored
    assert restored.count("réseau de neurones") == 2


def test_glossary_respects_word_boundaries():
    glossary = [GlossaryEntry(source="cat", target="chat")]
    guarded = protect_text("The catalog and the cat.", glossary=glossary, token_prefix="wb")
    assert "catalog" in guarded.protected  # pas de remplacement à l'intérieur d'un mot
    restored = restore_text(guarded.protected.replace("cat", "machin"), guarded)
    # Seule l'occurrence « cat » isolée a été tokenisée puis restaurée en « chat ».
    assert "machin" in restored
    assert guarded.tokens and list(guarded.tokens.values()) == ["chat"]


def test_proper_names_rules():
    # Nom en milieu de phrase protégé.
    guarded = protect_text("We met Alice in Paris yesterday.", preserve_codes=False, token_prefix="n1")
    assert "Alice" in guarded.tokens.values()
    assert "Paris" in guarded.tokens.values()
    # Le premier mot d'une phrase isolé n'est pas figé.
    guarded2 = protect_text("The report was written by Alice.", preserve_codes=False, token_prefix="n2")
    assert "The" not in guarded2.tokens.values()
    assert "Alice" in guarded2.tokens.values()
    # Séquence de plusieurs mots capitalisés protégée (même en début de phrase).
    guarded3 = protect_text("United States of America is large.", preserve_codes=False, token_prefix="n3")
    assert "United States of America" in guarded3.tokens.values()
    # « The Old Book » en début de phrase n'est pas un nom propre (mot grammatical).
    guarded4 = protect_text("The Old Book is here.", preserve_codes=False, token_prefix="n4")
    assert "The Old Book" not in guarded4.tokens.values()


def test_preserve_names_can_be_disabled():
    guarded = protect_text("We met Alice in Paris.", preserve_names=False, preserve_codes=False, token_prefix="off")
    assert guarded.tokens == {}
    assert guarded.protected == "We met Alice in Paris."


def test_tokens_survive_translation_with_spaces_around():
    guarded = protect_text("We visited New York in spring.", preserve_names=True, preserve_codes=True, token_prefix="sp")
    assert list(guarded.tokens.values()) == ["New York"]
    token = next(iter(guarded.tokens))
    restored = restore_text(f"Nous avons visité {token} au printemps.", guarded)
    assert restored == "Nous avons visité New York au printemps."


def test_parse_glossary_lines():
    entries = parse_glossary_lines(
        "neural network = réseau de neurones\n# commentaire\nAPI => API\n\ncloud : nuage\nligne sans separateur\n"
    )
    assert [(e.source, e.target) for e in entries] == [
        ("neural network", "réseau de neurones"),
        ("API", "API"),
        ("cloud", "nuage"),
    ]
