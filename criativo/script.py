"""Estrutura do roteiro de um criativo."""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class CopyMode(str, Enum):
    WHITE = "white"
    MODERADO = "moderado"
    AGRESSIVO = "agressivo"


class LineRole(str, Enum):
    HOOK = "hook"
    DEVELOPMENT = "development"
    BENEFIT = "benefit"
    DEMO = "demo"
    OFFER = "offer"
    CTA = "cta"


class Callout(BaseModel):
    """Elemento de apoio pequeno que aponta um benefício no momento em que ele aparece.

    kind: "check" (✅ benefício), "clock" (⏰ horário/tempo), "label" (rótulo simples),
          "button" (botão "Saiba mais" com toque, usado no CTA).
    """
    kind: str = "label"
    text: str
    y: float | None = None  # posição vertical (fração da altura); padrão depende do tipo


class ScriptLine(BaseModel):
    text: str
    role: LineRole = LineRole.DEVELOPMENT
    # Palavras a destacar na legenda (no máximo 1 ou 2 por frase).
    highlight: list[str] = Field(default_factory=list)
    # Indica ao editor que tipo de imagem cobre a fala (ex.: "dobrando", "painel").
    scene_hint: str = ""
    # Trecho de vídeo fixado manualmente (opcional).
    asset_id: str | None = None
    source_in: float | None = None
    source_out: float | None = None
    # Selo de contexto no topo (ex.: "⏰ SEM TEMPO?"). Fica na tela até a próxima fala com selo.
    tag: str = ""
    callout: Callout | None = None
    # Índices dos fatos do produto que sustentam a frase.
    fact_refs: list[int] = Field(default_factory=list)

    @field_validator("text")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("fala vazia")
        return v


class Script(BaseModel):
    angle: str = ""
    mode: CopyMode = CopyMode.WHITE
    title: str = ""
    # Selo de oferta exibido abaixo do título (ex.: "Condição exclusiva no Saiba Mais").
    badge: str = ""
    lines: list[ScriptLine]

    @field_validator("lines")
    @classmethod
    def _non_empty(cls, v: list[ScriptLine]) -> list[ScriptLine]:
        if not v:
            raise ValueError("o roteiro precisa de pelo menos uma fala")
        return v

    def full_text(self) -> str:
        return " ".join(line.text for line in self.lines)
