"""Análise de produto: responde às 10 perguntas antes de qualquer copy."""
from __future__ import annotations

from pydantic import BaseModel, Field

from ..models import Offer, Product
from .llm import LLM, get_llm
from .principles import PRINCIPIOS


class FeatureBenefit(BaseModel):
    caracteristica: str
    beneficio: str = Field(description="o que a característica muda na vida do consumidor")
    fato: int = Field(description="índice do fato cadastrado que comprova a característica")


class ProductAnalysis(BaseModel):
    o_que_e: str
    problema_que_resolve: str
    beneficio_principal: str
    por_que_comprar: str
    publico: str
    diferencial: str
    melhor_argumento: str
    como_demonstrar: list[str] = Field(description="ações visuais que provam o benefício")
    ganchos: list[str] = Field(description="8 ganchos diferentes, de tipos variados")
    chamadas: list[str] = Field(description="4 chamadas para ação")
    caracteristicas_beneficios: list[FeatureBenefit]
    angulos: list[str] = Field(description="estratégias de venda distintas para este produto")
    cuidados: list[str] = Field(description="o que NÃO pode ser dito por falta de comprovação")


def describe_product(product: Product, offer: Offer | None) -> str:
    facts = "\n".join(f"  [{i}] {f['text']}" + (f" (fonte: {f['source']})" if f.get("source") else "")
                      for i, f in enumerate(product.facts or []))
    lines = [f"Produto: {product.name}", f"Categoria: {product.category or '-'}",
             f"Descrição: {product.description or '-'}", f"Público informado: {product.target_audience or '-'}",
             "Fatos comprovados (únicas afirmações permitidas):", facts or "  (nenhum)"]
    if offer is not None:
        o = []
        if getattr(offer, "show_price", False):
            if offer.promo_price is not None:
                o.append(f"preço promocional R$ {offer.promo_price:.2f}".replace(".", ","))
            if offer.original_price is not None:
                o.append(f"preço original R$ {offer.original_price:.2f}".replace(".", ","))
        else:
            o.append("exibição de preço DESLIGADA: não mencione valores")
        if offer.discount_pct:
            o.append(f"desconto de {offer.discount_pct:g}%")
        if offer.free_shipping:
            o.append("frete grátis")
        if offer.conditions:
            o.append(f"condições: {offer.conditions}")
        if offer.limited_stock:
            o.append(f"estoque limitado comprovado: {offer.limited_stock_evidence}")
        if offer.valid_until:
            o.append(f"oferta válida até {offer.valid_until:%d/%m/%Y}")
        lines.append("Oferta cadastrada: " + "; ".join(o))
    else:
        lines.append("Oferta: nenhuma cadastrada (não fale de preço, desconto, frete ou prazo).")
    return "\n".join(lines)


def analyze_product(product: Product, offer: Offer | None, llm: LLM | None = None) -> ProductAnalysis:
    llm = llm or get_llm()
    system = PRINCIPIOS + "\nTarefa: analisar o produto antes de criar qualquer criativo."
    content = [{"type": "text", "text": describe_product(product, offer) + """

Responda às perguntas:
1. O que é o produto? 2. Qual problema ele resolve? 3. Qual é o principal benefício?
4. Por que alguém compraria? 5. Qual público teria mais interesse? 6. Qual característica o torna interessante?
7. Qual é o melhor argumento de venda? 8. Como demonstrar visualmente o benefício?
9. Que ganchos interromperiam a rolagem (varie: curiosidade, problema e solução, benefício, oferta, demonstração)?
10. Que chamadas despertariam desejo de compra?
Liste também as características com seus benefícios (cada uma ligada a um fato cadastrado), ângulos de venda
distintos e os cuidados (o que não pode ser dito)."""}]
    return llm.structured(system, content, ProductAnalysis, effort="high")
