from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..script import Script


class Fact(BaseModel):
    text: str
    source: str = ""


class ProductIn(BaseModel):
    name: str
    category: str = ""
    description: str = ""
    facts: list[Fact] = Field(default_factory=list)
    target_audience: str = ""


class OfferIn(BaseModel):
    show_price: bool = False
    original_price: float | None = None
    promo_price: float | None = None
    discount_pct: float | None = None
    free_shipping: bool = False
    conditions: str = ""
    limited_stock: bool = False
    limited_stock_evidence: str = ""
    valid_until: datetime | None = None


class ProjectIn(BaseModel):
    product_id: str
    name: str
    settings: dict = Field(default_factory=dict)


class CreativeIn(BaseModel):
    script: Script
    settings: dict = Field(default_factory=dict)
    slot: int | None = None


class CreativeChange(BaseModel):
    """Alteração parcial: só o que vier preenchido muda; o resto é herdado da versão anterior."""
    script: Script | None = None
    settings: dict = Field(default_factory=dict)
    title: str | None = None
    badge: str | None = None
    mode: str | None = None


class AuthorizeIn(BaseModel):
    authorized_by: str
    note: str
    license_type: str = ""
    expires_at: datetime | None = None


class ReferenceIn(BaseModel):
    url: str
    note: str = ""
    product_id: str | None = None


class GenerateIn(BaseModel):
    count: int = Field(3, ge=1, le=10)
    mode: str | None = None          # white | moderado | agressivo (padrão: o do projeto)
    produce: bool = True             # já renderiza os vídeos depois de escrever os roteiros
    # Formato de cada vídeo do lote (substitui count): "legenda" = título + legenda,
    # "oferta" = título + preço/oferta sem legenda, null = selos + legenda.
    # Ex.: ["legenda", "legenda", "oferta", "oferta"]
    layouts: list[Literal["legenda", "oferta"] | None] | None = Field(None, max_length=10)
