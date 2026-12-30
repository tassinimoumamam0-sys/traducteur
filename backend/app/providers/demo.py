"""Moteur de démonstration hors-ligne.

Ce fournisseur n'est PAS un vrai moteur de traduction : il applique un petit
lexique anglais -> français pour permettre de tester l'interface et le pipeline
sans clé API. L'interface l'indique explicitement à l'utilisateur.
"""

from __future__ import annotations

import re
from typing import Sequence

from app.models import ProviderDescriptor
from app.providers.base import ProviderCallOptions, TranslationProvider, TranslationUnit

_PHRASES: list[tuple[str, str]] = [
    ("all rights reserved", "tous droits réservés"),
    ("table of contents", "table des matières"),
    ("once upon a time", "il était une fois"),
    ("in conclusion", "en conclusion"),
    ("for example", "par exemple"),
    ("such as", "tel que"),
    ("according to", "selon"),
    ("in order to", "afin de"),
    ("as well as", "ainsi que"),
    ("thank you", "merci"),
    ("read more", "lire la suite"),
    ("chapter", "chapitre"),
    ("introduction", "introduction"),
    ("conclusion", "conclusion"),
    ("preface", "préface"),
    ("appendix", "annexe"),
    ("contents", "sommaire"),
    ("summary", "résumé"),
    ("acknowledgements", "remerciements"),
    ("acknowledgments", "remerciements"),
    ("references", "références"),
    ("bibliography", "bibliographie"),
    ("index", "index"),
    ("glossary", "glossaire"),
    ("foreword", "avant-propos"),
    ("epilogue", "épilogue"),
    ("prologue", "prologue"),
    ("copyright", "droits d'auteur"),
    ("publisher", "éditeur"),
    ("author", "auteur"),
    ("edition", "édition"),
    ("volume", "volume"),
    ("part", "partie"),
    ("section", "section"),
    ("figure", "figure"),
    ("table", "tableau"),
    ("page", "page"),
    ("notes", "notes"),
    ("note", "note"),
    ("footnote", "note de bas de page"),
]

_WORDS: dict[str, str] = {
    "the": "le", "a": "un", "an": "un", "and": "et", "or": "ou", "but": "mais",
    "with": "avec", "without": "sans", "for": "pour", "from": "de", "to": "à",
    "of": "de", "in": "dans", "on": "sur", "at": "à", "by": "par", "as": "comme",
    "is": "est", "are": "sont", "was": "était", "were": "étaient", "be": "être",
    "been": "été", "being": "étant", "have": "avoir", "has": "a", "had": "avait",
    "will": "va", "would": "serait", "can": "peut", "could": "pourrait",
    "should": "devrait", "must": "doit", "may": "peut", "might": "pourrait",
    "do": "faire", "does": "fait", "did": "a fait", "not": "ne pas", "no": "non",
    "this": "ce", "that": "cela", "these": "ces", "those": "ceux",
    "it": "il", "its": "son", "their": "leur", "they": "ils", "we": "nous",
    "you": "vous", "he": "il", "she": "elle", "his": "son", "her": "sa",
    "our": "notre", "your": "votre", "my": "mon", "i": "je",
    "all": "tous", "every": "chaque", "each": "chaque", "some": "certains",
    "many": "beaucoup", "more": "plus", "most": "la plupart", "other": "autre",
    "new": "nouveau", "good": "bon", "great": "grand", "small": "petit",
    "large": "grand", "first": "premier", "second": "deuxième", "last": "dernier",
    "next": "suivant", "only": "seulement", "also": "aussi", "very": "très",
    "when": "quand", "where": "où", "while": "pendant que", "if": "si",
    "then": "alors", "than": "que", "because": "parce que", "so": "donc",
    "into": "dans", "over": "sur", "under": "sous", "between": "entre",
    "through": "à travers", "about": "à propos de", "after": "après",
    "before": "avant", "during": "pendant", "within": "dans", "against": "contre",
    "document": "document", "documents": "documents", "file": "fichier",
    "files": "fichiers", "book": "livre", "books": "livres", "text": "texte",
    "texts": "textes", "word": "mot", "words": "mots", "sentence": "phrase",
    "sentences": "phrases", "paragraph": "paragraphe", "paragraphs": "paragraphes",
    "line": "ligne", "lines": "lignes", "chapter": "chapitre", "chapters": "chapitres",
    "title": "titre", "titles": "titres", "heading": "titre", "headings": "titres",
    "image": "image", "images": "images", "picture": "image", "pictures": "images",
    "figure": "figure", "figures": "figures", "table": "tableau", "tables": "tableaux",
    "translation": "traduction", "translations": "traductions",
    "translate": "traduire", "translated": "traduit", "translator": "traducteur",
    "language": "langue", "languages": "langues", "french": "français",
    "english": "anglais", "reader": "lecteur", "readers": "lecteurs",
    "reading": "lecture", "read": "lire", "writing": "écriture", "write": "écrire",
    "written": "écrit", "work": "œuvre", "works": "œuvres", "world": "monde",
    "life": "vie", "time": "temps", "times": "temps", "day": "jour", "days": "jours",
    "night": "nuit", "year": "année", "years": "années", "people": "personnes",
    "person": "personne", "man": "homme", "woman": "femme", "men": "hommes",
    "women": "femmes", "child": "enfant", "children": "enfants", "home": "maison",
    "house": "maison", "city": "ville", "country": "pays", "countries": "pays",
    "water": "eau", "fire": "feu", "earth": "terre", "air": "air", "light": "lumière",
    "dark": "sombre", "darkness": "obscurité", "sun": "soleil", "moon": "lune",
    "star": "étoile", "stars": "étoiles", "sky": "ciel", "sea": "mer", "river": "rivière",
    "mountain": "montagne", "forest": "forêt", "tree": "arbre", "flower": "fleur",
    "heart": "cœur", "mind": "esprit", "soul": "âme", "hand": "main", "hands": "mains",
    "eye": "œil", "eyes": "yeux", "voice": "voix", "name": "nom", "names": "noms",
    "story": "histoire", "stories": "histoires", "history": "histoire",
    "science": "science", "knowledge": "connaissance", "truth": "vérité",
    "freedom": "liberté", "peace": "paix", "war": "guerre", "love": "amour",
    "hope": "espoir", "fear": "peur", "joy": "joie", "power": "pouvoir",
    "law": "loi", "laws": "lois", "right": "droit", "rights": "droits",
    "free": "gratuit", "faithful": "fidèle", "faithfully": "fidèlement",
    "complete": "complet", "entire": "entier", "full": "complet", "exact": "exact",
    "original": "original", "originale": "originale", "layout": "mise en page",
    "format": "format", "structure": "structure", "page": "page", "pages": "pages",
    "content": "contenu", "contents": "contenu", "information": "information",
    "data": "données", "example": "exemple", "examples": "exemples",
    "important": "important", "important": "important", "necessary": "nécessaire",
    "possible": "possible", "different": "différent", "same": "même",
    "use": "utiliser", "used": "utilisé", "using": "utilisant", "make": "faire",
    "made": "fait", "take": "prendre", "taken": "pris", "give": "donner",
    "given": "donné", "find": "trouver", "found": "trouvé", "know": "savoir",
    "known": "connu", "think": "penser", "see": "voir", "seen": "vu",
    "come": "venir", "go": "aller", "say": "dire", "said": "dit", "tell": "dire",
    "ask": "demander", "keep": "garder", "kept": "gardé", "leave": "quitter",
    "call": "appeler", "called": "appelé", "need": "besoin", "want": "vouloir",
    "like": "comme", "look": "regarder", "show": "montrer", "shown": "montré",
    "try": "essayer", "help": "aider", "change": "changer", "changed": "changé",
    "preserve": "préserver", "preserved": "préservé", "protect": "protéger",
    "keep": "garder", "save": "enregistrer", "download": "télécharger",
    "upload": "téléverser", "send": "envoyer", "receive": "recevoir",
    "open": "ouvrir", "close": "fermer", "start": "commencer", "begin": "commencer",
    "end": "fin", "continue": "continuer", "stop": "arrêter", "wait": "attendre",
    "here": "ici", "there": "là", "now": "maintenant", "always": "toujours",
    "never": "jamais", "often": "souvent", "sometimes": "parfois",
    "yes": "oui", "well": "bien", "better": "mieux", "best": "meilleur",
    "one": "un", "two": "deux", "three": "trois", "four": "quatre", "five": "cinq",
    "six": "six", "seven": "sept", "eight": "huit", "nine": "neuf", "ten": "dix",
    "hundred": "cent", "thousand": "mille", "million": "million",
    "mr": "m.", "mrs": "mme", "dr": "dr", "sir": "monsieur", "madam": "madame",
    "hello": "bonjour", "goodbye": "au revoir", "welcome": "bienvenue",
    "please": "s'il vous plaît", "sorry": "désolé", "thanks": "merci",
    "morning": "matin", "evening": "soir", "today": "aujourd'hui",
    "tomorrow": "demain", "yesterday": "hier", "week": "semaine", "month": "mois",
    "house": "maison", "room": "pièce", "door": "porte", "window": "fenêtre",
    "road": "route", "way": "chemin", "place": "lieu", "point": "point",
    "question": "question", "answer": "réponse", "problem": "problème",
    "idea": "idée", "ideas": "idées", "reason": "raison", "result": "résultat",
    "results": "résultats", "number": "nombre", "numbers": "nombres",
    "part": "partie", "parts": "parties", "side": "côté", "end": "fin",
    "beginning": "début", "middle": "milieu", "around": "autour",
    "above": "au-dessus", "below": "en dessous", "near": "près", "far": "loin",
    "long": "long", "short": "court", "old": "vieux", "young": "jeune",
    "high": "haut", "low": "bas", "true": "vrai", "false": "faux",
    "beautiful": "beau", "happy": "heureux", "sad": "triste", "strong": "fort",
    "weak": "faible", "easy": "facile", "difficult": "difficile",
    "sun": "soleil", "rain": "pluie", "wind": "vent", "snow": "neige",
    "cloud": "nuage", "bird": "oiseau", "birds": "oiseaux", "fish": "poisson",
    "dog": "chien", "cat": "chat", "horse": "cheval", "king": "roi",
    "queen": "reine", "friend": "ami", "friends": "amis", "family": "famille",
    "mother": "mère", "father": "père", "brother": "frère", "sister": "sœur",
    "son": "fils", "daughter": "fille", "teacher": "enseignant",
    "student": "étudiant", "students": "étudiants", "school": "école",
    "university": "université", "question": "question", "war": "guerre",
}
# Nettoyage des doublons de clés éventuels (le dernier gagne).
_WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
_PHRASE_PATTERNS = [
    (re.compile(r"(?<![\w])" + re.escape(src) + r"(?![\w])", re.IGNORECASE), dst)
    for src, dst in sorted(_PHRASES, key=lambda item: len(item[0]), reverse=True)
]


def _match_case(source: str, target: str) -> str:
    if source.isupper() and len(source) > 1:
        return target.upper()
    if source[:1].isupper():
        return target[:1].upper() + target[1:]
    return target


def _translate_plain(text: str) -> str:
    # Les jetons de protection et les codes sont laissés intacts par le lexique
    # (ils ne contiennent pas de mots anglais isolés).
    result = text
    for pattern, target in _PHRASE_PATTERNS:
        result = pattern.sub(lambda m: _match_case(m.group(0), target), result)

    def repl(match: re.Match[str]) -> str:
        word = match.group(0)
        key = word.lower()
        if key not in _WORDS:
            return word
        return _match_case(word, _WORDS[key])

    return _WORD_RE.sub(repl, result)


class DemoProvider(TranslationProvider):
    def __init__(self) -> None:
        super().__init__(
            ProviderDescriptor(
                id="demo",
                label="Démo hors-ligne (lexique)",
                description=(
                    "Moteur de démonstration sans réseau : traduit un petit lexique "
                    "anglais-français. Ne remplace pas un vrai moteur pour un document réel."
                ),
                kind="demo",
                is_local=True,
                requires_key=False,
                is_demo=True,
                detail="Aucun modèle de traduction chargé — mode vitrine.",
            )
        )

    async def translate(
        self,
        units: Sequence[TranslationUnit],
        options: ProviderCallOptions,
    ) -> dict[str, str]:
        return {unit.id: _translate_plain(unit.text) for unit in units}

    async def health(self) -> tuple[bool, str]:
        return True, "Lexique de démonstration (traduction non professionnelle)"
