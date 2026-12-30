"""Protection déterministe des codes, noms propres et termes de glossaire.

Les éléments à préserver sont remplacés par des jetons opaques avant l'appel au
fournisseur, puis restaurés après traduction. Si un jeton est perdu ou dupliqué,
le lot est rejeté et rejoué : jamais de texte silencieusement tronqué.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import Iterable, Sequence

from app.models import GlossaryEntry


class TextIntegrityError(Exception):
    """Un jeton de protection a été perdu, dupliqué ou altéré."""


@dataclass(frozen=True)
class ProtectedText:
    protected: str
    tokens: dict[str, str]

    @property
    def has_tokens(self) -> bool:
        return bool(self.tokens)

    def token_regex(self) -> re.Pattern[str] | None:
        if not self.tokens:
            return None
        return re.compile("|".join(re.escape(t) for t in self.tokens))


_URL_RE = re.compile(r"(?:https?|ftp)://[^\s<>\"')\]]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PRINTF_RE = re.compile(r"%\([A-Za-z_][\w]*\)[sdifr]|%\d+\$[sdifr]|%[sdifr]")
_TEMPLATE_RE = re.compile(
    r"\{\{[^{}\n]{1,100}\}\}|\$\{[^{}\n]{1,100}\}|\{[A-Za-z_][A-Za-z0-9_.-]{0,60}\}"
)
# Un sigle ne doit pas avaler la tête d'une référence technique comme « HTTP/2 ».
_ACRONYM_RE = re.compile(r"\b[A-Z]{2,6}\b(?![/_-][A-Za-z0-9])")
_FILE_EXTENSIONS = (
    r"pdf|docx|epub|json|jsonl|csv|xlsx|pptx|png|jpe?g|gif|svg|zip|txt|md|html?|rtf|odt"
    r"|ya?ml|xml|toml|ini|log|py|js|ts|css|sh|exe|sqlite3?"
)
# Sensible à la casse : les mots ordinaires ne sont pas confondus avec des codes.
_CODE_RE = re.compile(
    r"(?<![\w])(?:"
    # Noms de fichiers, y compris avec points internes : config_file.yaml, rapport.v2.pdf
    r"(?:[\w-]+\.)+(?:" + _FILE_EXTENSIONS + r")\b"
    # Références techniques : ISO-9001, HTTP/2, GPT-4, UTF-8
    r"|(?=[A-Za-z0-9._/-]*\d)(?=[A-Za-z0-9._/-]*[A-Z])[A-Z0-9][A-Z0-9._/-]{2,}"
    # snake_case / identifiants (jamais une partie d'un nom de fichier)
    r"|[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+(?!\.[A-Za-z])"
    # Versions : 3.14.1, v1.2
    r"|v?\d+(?:\.\d+){1,3}\b"
    r")(?![\w])"
)

# Un mot capitalisé peut contenir un point interne (U.S.A., St.Louis) mais jamais
# de point final : la ponctuation de fin de phrase n'appartient pas au nom.
_CAP_WORD_RE = re.compile(r"[A-ZÀ-ÖØ-Þ][\w'’\-]*(?:\.[\w'’\-]+)*")
_STOP_WORDS = {
    "The", "A", "An", "This", "That", "These", "Those", "Our", "Your", "Their",
    "Its", "His", "Her", "In", "On", "At", "For", "To", "From", "With", "By",
    "As", "If", "When", "While", "After", "Before", "Chapter", "Section", "Page",
    "Figure", "Table", "Part", "Book", "Volume", "Appendix", "Note", "Le", "La",
    "Les", "Un", "Une", "Des", "Ce", "Cette", "Ces", "Il", "Elle", "Ils", "Elles",
    "Nous", "Vous", "Je", "Tu", "On", "Et", "Mais", "Or", "Donc", "However",
    "Therefore", "Meanwhile", "Although", "Because", "Finally", "First", "Second",
}
_NAME_CONNECTORS = {"of", "the", "and", "de", "la", "le", "les", "del", "van", "von", "da", "di", "for", "&"}
_SENTENCE_END = ".?!;:\n\r"


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    replacement: str
    priority: int  # plus petit = plus prioritaire


def _is_word_char(char: str) -> bool:
    return char.isalnum() or char == "_"


def _glossary_pattern(entry: GlossaryEntry) -> re.Pattern[str]:
    escaped = re.escape(entry.source)
    prefix = r"(?<!\w)" if _is_word_char(entry.source[0]) else ""
    suffix = r"(?!\w)" if _is_word_char(entry.source[-1]) else ""
    return re.compile(prefix + escaped + suffix, re.IGNORECASE)


def _sentence_start(text: str, index: int) -> bool:
    j = index - 1
    while j >= 0 and text[j] in " \t\"'“‘«»([{":
        j -= 1
    if j < 0:
        return True
    if text[j] in _SENTENCE_END:
        return True
    # Début de ligne après un tiret de liste.
    line_start = text.rfind("\n", 0, index) + 1
    prefix = text[line_start:index].strip()
    return prefix in {"", "-", "*", "•", "–", "—"}


def _proper_name_spans(text: str) -> list[tuple[int, int]]:
    """Repère les noms propres de façon conservatrice.

    - séquences de >= 2 mots capitalisés (ex. « United States of America ») ;
    - mot capitalisé en milieu de phrase (ex. « Paris », « Alice ») ;
    - les mots en début de phrase ne sont protégés que s'ils font partie d'une
      séquence de plusieurs mots capitalisés, pour éviter de figer le premier
      mot de chaque phrase.
    """
    words = [(m.start(), m.end(), m.group(0)) for m in _CAP_WORD_RE.finditer(text)]
    if not words:
        return []

    spans: list[tuple[int, int]] = []
    i = 0
    n = len(words)
    while i < n:
        start_i = words[i][0]
        end_i = words[i][1]
        if words[i][2].isupper() and len(words[i][2]) >= 2:
            i += 1
            continue  # sigles déjà couverts par les codes
        sentence_initial = _sentence_start(text, start_i)
        # Construit une séquence : mots capitalisés séparés par des connecteurs.
        j = i
        cap_count = 1
        last_end = end_i
        k = i + 1
        while k < n:
            gap = text[last_end:words[k][0]]
            between = gap.strip()
            if words[k][2].isupper() and len(words[k][2]) >= 2:
                break
            # Connecteur minuscule entre deux mots capitalisés ?
            connector_ok = False
            connector_end = last_end
            if between and between.lower() in _NAME_CONNECTORS and gap and not gap.startswith("\n") and len(between.split()) == 1:
                connector_ok = True
            elif between == "" or re.fullmatch(r"[ \t]+", gap):
                connector_ok = True
            if not connector_ok:
                break
            candidate_end = words[k][1]
            # Vérifie qu'il n'y a pas de minuscule avant ce mot dans le même segment.
            j = k
            cap_count += 1
            last_end = candidate_end
            k += 1
        first_word = words[i][2]
        if cap_count >= 2:
            # « The Document » en début de phrase n'est pas un nom propre.
            if sentence_initial and first_word in _STOP_WORDS:
                # « The Document » ou « This Chapter » en début de phrase n'est
                # pas un nom propre : on ignore toute la séquence.
                i = max(k, i + 1)
                continue
            spans.append((start_i, last_end))
            i = k
        else:
            if not sentence_initial and first_word not in _STOP_WORDS and len(first_word) > 1:
                spans.append((start_i, end_i))
            i += 1
    return spans


def protect_text(
    text: str,
    *,
    preserve_names: bool = True,
    preserve_codes: bool = True,
    glossary: Sequence[GlossaryEntry] = (),
    token_prefix: str | None = None,
) -> ProtectedText:
    """Remplace les éléments à préserver par des jetons uniques."""
    prefix = token_prefix or secrets.token_hex(3)
    spans: list[_Span] = []

    # 1. Glossaire : prioritaire, remplacé par la traduction imposée au moment de la restauration.
    seen_glossary_ranges: list[tuple[int, int]] = []
    for entry in sorted(glossary, key=lambda e: len(e.source), reverse=True):
        pattern = _glossary_pattern(entry)
        for match in pattern.finditer(text):
            s, e = match.span()
            if any(not (e <= a or s >= b) for a, b in seen_glossary_ranges):
                continue
            seen_glossary_ranges.append((s, e))
            spans.append(_Span(s, e, entry.target, 0))

    # 2. Éléments techniques toujours préservés (URL, e-mails, variables, sigles).
    for pattern in (_URL_RE, _EMAIL_RE, _PRINTF_RE, _TEMPLATE_RE, _ACRONYM_RE):
        for match in pattern.finditer(text):
            spans.append(_Span(match.start(), match.end(), match.group(0), 1))

    # 3. Codes techniques.
    if preserve_codes:
        for match in _CODE_RE.finditer(text):
            value = match.group(0)
            # Un simple nombre décimal (ex. « 3.14 ») est conservé; les mots
            # ordinaires contenant un point sont filtrés par la regex cased.
            if value[0].isdigit() and "." in value and not re.search(r"[A-Za-z]", value):
                spans.append(_Span(match.start(), match.end(), value, 2))
            elif any(ch.isdigit() or ch == "_" for ch in value) or re.search(
                r"\.(?:pdf|docx|epub|json|csv|xlsx|pptx|png|jpe?g|gif|svg|zip|txt|md|html?|rtf|odt)$",
                value,
                re.IGNORECASE,
            ):
                spans.append(_Span(match.start(), match.end(), value, 2))

    # 4. Noms propres.
    if preserve_names:
        for s, e in _proper_name_spans(text):
            spans.append(_Span(s, e, text[s:e], 3))

    # Résolution des chevauchements : priorité puis position, pas de chevauchement partiel.
    spans.sort(key=lambda sp: (sp.priority, sp.start, -(sp.end - sp.start)))
    chosen: list[_Span] = []
    for span in spans:
        conflict = False
        for other in chosen:
            if span.start < other.end and span.end > other.start:
                conflict = True
                break
        if not conflict:
            chosen.append(span)
    chosen.sort(key=lambda sp: sp.start)

    if not chosen:
        return ProtectedText(protected=text, tokens={})

    pieces: list[str] = []
    tokens: dict[str, str] = {}
    cursor = 0
    for idx, span in enumerate(chosen):
        token = f"{{{{TFFKEEP_{prefix}_{idx}}}}}"
        pieces.append(text[cursor:span.start])
        pieces.append(token)
        tokens[token] = span.replacement
        cursor = span.end
    pieces.append(text[cursor:])
    return ProtectedText(protected="".join(pieces), tokens=tokens)


def restore_text(translation: str, protected: ProtectedText) -> str:
    """Restaure les jetons et vérifie qu'aucun n'a été perdu ou dupliqué."""
    if not isinstance(translation, str):
        raise TextIntegrityError("Le fournisseur n'a pas renvoyé de texte.")
    restored = translation.strip()
    if not protected.tokens:
        return restored

    tokens_found = protected.token_regex().findall(restored)  # type: ignore[union-attr]
    missing = [token for token in protected.tokens if token not in tokens_found]
    duplicated = [token for token in protected.tokens if tokens_found.count(token) > 1]
    unknown = [token for token in tokens_found if token not in protected.tokens]
    if missing or duplicated or unknown:
        details = []
        if missing:
            details.append(f"{len(missing)} jeton(s) perdu(s)")
        if duplicated:
            details.append(f"{len(duplicated)} jeton(s) dupliqué(s)")
        if unknown:
            details.append("jeton(s) inconnu(s)")
        raise TextIntegrityError(
            "Sortie du fournisseur non fidèle (" + ", ".join(details) + ")."
        )

    for token, original in protected.tokens.items():
        restored = restored.replace(token, original)
    return restored.strip()


def parse_glossary_lines(raw: str) -> list[GlossaryEntry]:
    """Parse un glossaire texte `source = cible` (utile côté tests/CLI)."""
    entries: list[GlossaryEntry] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=>", "=", ":"):
            if sep in line:
                source, target = line.split(sep, 1)
                source, target = source.strip(), target.strip()
                if source and target:
                    entries.append(GlossaryEntry(source=source, target=target))
                break
    return entries


def apply_protection_to_units(
    units: Iterable[tuple[str, str]],
    *,
    preserve_names: bool,
    preserve_codes: bool,
    glossary: Sequence[GlossaryEntry] = (),
) -> list[tuple[str, str, ProtectedText]]:
    """Applique `protect_text` à une liste de (id, texte)."""
    return [
        (
            unit_id,
            guarded.protected,
            guarded,
        )
        for unit_id, text in units
        for guarded in [
            protect_text(
                text,
                preserve_names=preserve_names,
                preserve_codes=preserve_codes,
                glossary=glossary,
            )
        ]
    ]
