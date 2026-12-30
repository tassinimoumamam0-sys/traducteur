"""Couche d'abstraction des fournisseurs de traduction.

Tous les fournisseurs (LLM local, API cloud, LibreTranslate, moteur de
démonstration, faux fournisseur de test) implémentent la même interface
`TranslationProvider`. Le pipeline documentaire ne dépend jamais d'un
fournisseur concret.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Sequence

from app.models import GlossaryEntry, ProviderDescriptor


@dataclass(frozen=True)
class TranslationUnit:
    """Un fragment de texte à traduire, identifié de façon stable."""

    id: str
    text: str


@dataclass(frozen=True)
class ProviderCallOptions:
    source_lang: str = "auto"
    target_lang: str = "fr"
    preserve_names: bool = True
    preserve_codes: bool = True
    glossary: tuple[GlossaryEntry, ...] = field(default_factory=tuple)


class TranslationProviderError(Exception):
    """Erreur de fournisseur ; `retryable` pilote la reprise du lot."""

    def __init__(self, message: str, *, retryable: bool = True, code: str = "provider_error"):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.code = code


class TranslationIntegrityError(TranslationProviderError):
    """Le fournisseur a omis, dupliqué ou altéré une partie du texte."""

    def __init__(self, message: str):
        super().__init__(message, retryable=True, code="integrity_error")


class TranslationProvider(ABC):
    """Interface commune.

    `translate` reçoit un lot de fragments et DOIT renvoyer un dictionnaire
    couvrant exactement les mêmes identifiants. Le pipeline vérifie ensuite
    cette complétude avant d'accepter le lot.
    """

    def __init__(self, descriptor: ProviderDescriptor):
        self.descriptor = descriptor

    @property
    def id(self) -> str:
        return self.descriptor.id

    @abstractmethod
    async def translate(
        self,
        units: Sequence[TranslationUnit],
        options: ProviderCallOptions,
    ) -> dict[str, str]:
        raise NotImplementedError

    async def health(self) -> tuple[bool, str]:
        return True, ""

    async def aclose(self) -> None:  # pragma: no cover - libération de ressources
        return None
