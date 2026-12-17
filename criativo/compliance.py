"""Verificador de conformidade da copy.

Garante que o roteiro não invente preço, desconto, frete, escassez ou resultados.
Erros bloqueiam a produção; avisos são mostrados ao usuário.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .models import Offer, Product
from .script import Script

MAX_TITLE_CHARS = 32  # título curto: uma linha, lido num relance


@dataclass
class Issue:
    level: str  # "error" | "warning"
    where: str  # "title", "badge", "line 3"
    message: str

    def as_dict(self) -> dict:
        return {"level": self.level, "where": self.where, "message": self.message}


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


_PRICE = re.compile(r"r\$\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{2})?|[0-9]+(?:,[0-9]{2})?)")
_PERCENT = re.compile(r"([0-9]{1,3})\s*(?:%|por cento)")

SCARCITY = [
    "estoque acab", "ultimas unidades", "ultimas pecas", "restam poucas", "restam apenas",
    "acabando", "esgota", "antes que acabe",
]
URGENCY_DATED = ["so hoje", "somente hoje", "apenas hoje", "por tempo limitado", "acaba hoje", "ultimo dia", "ate meia-noite"]
FREE_SHIPPING = ["frete gratis", "frete gratuito", "entrega gratis", "sem frete"]
FORBIDDEN_CLAIMS = [
    "resultado garantido", "garantia de resultado", "100% garantido", "cura ", "emagrece garantido",
    "perca [0-9]+ ?kg", "elimina [0-9]+ ?kg", "sem nenhum esforco",
]


def _price_value(raw: str) -> float:
    return float(raw.replace(".", "").replace(",", "."))


def _check_text(text: str, where: str, offer: Offer | None, issues: list[Issue]) -> None:
    n = _norm(text)

    # "menos de R$ 100" é comparação, não preço: verificada separadamente abaixo
    n_prices = re.sub(r"(menos de|abaixo de|nem chega a)\s*r\$\s*[0-9.,]+", " ", n)
    prices = [_price_value(m) for m in _PRICE.findall(n_prices)]
    if n_prices != n and (offer is None or not offer.show_price):
        issues.append(Issue("error", where, "o texto compara preço, mas a exibição de preço está desligada"))
    if prices:
        if offer is None or not offer.show_price:
            issues.append(Issue("error", where, "o texto menciona preço, mas a exibição de preço está desligada"))
        else:
            allowed = {p for p in (offer.promo_price, offer.original_price) if p is not None}
            for p in prices:
                if p not in allowed:
                    issues.append(Issue("error", where, f"preço R$ {p:.2f} não confere com a oferta cadastrada"))

    if "menos de r$" in n and offer is not None and offer.show_price:
        # "menos de R$ 100" é verdadeiro somente se o preço cobrado for menor.
        m = re.search(r"menos de r\$\s*([0-9.,]+)", n)
        price = offer.promo_price or offer.original_price
        if m and price is not None and not price < _price_value(m.group(1).rstrip(".,")):
            issues.append(Issue("error", where, "a comparação 'menos de R$' não confere com o preço cadastrado"))

    for pct in _PERCENT.findall(n):
        if offer is None or offer.discount_pct is None or float(pct) != float(offer.discount_pct):
            issues.append(Issue("error", where, f"desconto de {pct}% não está cadastrado na oferta"))
    if ("desconto" in n or "promocao" in n) and (offer is None or (offer.discount_pct is None and offer.original_price is None)):
        issues.append(Issue("error", where, "o texto fala em desconto/promoção, mas a oferta não tem desconto cadastrado"))

    if any(k in n for k in FREE_SHIPPING) and (offer is None or not offer.free_shipping):
        issues.append(Issue("error", where, "frete grátis não está cadastrado na oferta"))

    if any(k in n for k in SCARCITY) and (offer is None or not offer.limited_stock):
        issues.append(Issue("error", where, "escassez sem comprovação: a oferta não tem estoque limitado cadastrado"))
    if any(k in n for k in URGENCY_DATED) and (offer is None or offer.valid_until is None):
        issues.append(Issue("error", where, "urgência sem prazo real: a oferta não tem data de validade cadastrada"))

    for pat in FORBIDDEN_CLAIMS:
        if re.search(pat, n):
            issues.append(Issue("error", where, "promessa de resultado que não pode ser garantida"))
            break


def check_script(script: Script, product: Product, offer: Offer | None) -> list[Issue]:
    issues: list[Issue] = []
    if script.title:
        _check_text(script.title, "title", offer, issues)
        if len(script.title) > MAX_TITLE_CHARS:
            issues.append(Issue("warning", "title", f"título longo ({len(script.title)} caracteres); o ideal é até {MAX_TITLE_CHARS}"))
    if script.badge:
        _check_text(script.badge, "badge", offer, issues)
    n_facts = len(product.facts or [])
    for i, line in enumerate(script.lines, start=1):
        _check_text(line.text, f"line {i}", offer, issues)
        for ref in line.fact_refs:
            if ref < 0 or ref >= n_facts:
                issues.append(Issue("error", f"line {i}", f"a frase cita o fato #{ref}, que não existe no cadastro do produto"))
        if len(line.text) > 140:
            issues.append(Issue("warning", f"line {i}", "fala longa; frases curtas soam mais naturais na narração"))
    return issues


def has_errors(issues: list[Issue]) -> bool:
    return any(i.level == "error" for i in issues)
