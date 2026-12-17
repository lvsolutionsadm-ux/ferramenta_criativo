"""Textos de oferta para a tela, gerados SOMENTE a partir da oferta cadastrada.

Nada aqui é inventado: cada frase só aparece se o dado correspondente existir e,
no caso de valores, se a exibição de preço estiver ligada.
"""
from __future__ import annotations

import math


def brl(value: float) -> str:
    s = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s.removesuffix(',00')}"


NICE = [20, 30, 50, 100, 150, 200, 250, 300, 400, 500, 1000, 1500, 2000, 3000, 5000]


def _round_up(price: float) -> int:
    """Menor valor "redondo" de marketing acima do preço (ex.: 89,90 -> 100)."""
    for v in NICE:
        if v > price:
            return v
    return int(math.ceil((price + 0.01) / 1000) * 1000)


def offer_headlines(offer) -> list[str]:
    """Opções verdadeiras de texto de oferta, da mais forte para a mais suave."""
    if offer is None:
        return []
    out: list[str] = []
    price = offer.promo_price if offer.promo_price is not None else offer.original_price
    if offer.discount_pct:
        out.append(f"{offer.discount_pct:g}% de desconto")
    if offer.show_price and price is not None:
        if offer.original_price is not None and offer.promo_price is not None and offer.original_price > offer.promo_price:
            out.append(f"De {brl(offer.original_price)} por {brl(offer.promo_price)}")
        limit = _round_up(price)
        if limit - price <= max(15.0, price * 0.2):  # "menos de" só quando o preço está perto do número redondo
            out.append(f"Por menos de {brl(limit)}")
        out.append(f"Por apenas {brl(price)}")
    if offer.free_shipping:
        out.append("Frete grátis")
    return out
