"""Planejador de variações: N criativos com estratégias realmente diferentes."""
from __future__ import annotations

from pydantic import BaseModel, Field

from .copywriter import Brief, VideoContext, write_script
from .llm import LLM, get_llm
from .principles import PRINCIPIOS
from .product_analysis import describe_product


class Strategy(BaseModel):
    angulo: str = Field(description="foco da comunicação (ex.: praticidade, economia de espaço, oferta)")
    tipo_gancho: str
    ideia_de_gancho: str
    video: str = Field(description="rótulo do vídeo mais adequado para este ângulo")
    por_que: str


class Plan(BaseModel):
    estrategias: list[Strategy]


def plan_strategies(product, offer, analysis: dict, videos: list[VideoContext], n: int,
                    preferences: list[str] | None = None, evidence: str = "", llm: LLM | None = None) -> list[Strategy]:
    llm = llm or get_llm()
    text = "\n\n".join(filter(None, [
        describe_product(product, offer),
        "Análise do produto:\n" + "\n".join(f"- {k}: {v}" for k, v in (analysis or {}).items()),
        "Vídeos:\n" + "\n".join(f"{v.label}: {(v.asset.analysis or {}).get('resumo', '')}" for v in videos),
        ("Preferências do administrador:\n- " + "\n- ".join(preferences)) if preferences else "",
        ("Resultados de campanhas anteriores (use como indício, não como verdade absoluta):\n" + evidence) if evidence else "",
        f"Crie {n} estratégias criativas DIFERENTES entre si: ângulo, tipo de gancho e ideia de gancho distintos. "
        "Não é para fazer variações cosméticas do mesmo vídeo. Se houver oferta cadastrada com preço visível, "
        "uma estratégia pode focar na oferta; se não houver, nenhuma pode.",
    ]))
    plan = llm.structured(PRINCIPIOS + "\nTarefa: planejar variações de criativos.",
                          [{"type": "text", "text": text}], Plan, effort="high")
    return plan.estrategias[:n]


def generate_variations(product, offer, analysis: dict, videos: list[VideoContext], n: int, mode: str,
                        preferences: list[str] | None = None, evidence: str = "", llm: LLM | None = None,
                        layouts: list[str | None] | None = None):
    from ..offers import offer_headlines

    llm = llm or get_llm()
    layouts = layouts or [None] * n
    heads = offer_headlines(offer)
    if "oferta" in layouts and not heads:
        raise ValueError("o formato 'oferta' precisa de uma oferta cadastrada (preço visível, desconto ou frete grátis)")
    strategies = plan_strategies(product, offer, analysis, videos, n, preferences, evidence, llm)
    results, used_hooks, k_offer = [], [], 0
    for st, layout in zip(strategies, layouts):
        preferred = [v for v in videos if v.label == st.video.strip().upper()] or videos
        ordered = preferred + [v for v in videos if v not in preferred]
        offer_text = ""
        if layout == "oferta":
            offer_text = heads[k_offer % len(heads)]  # varia o texto de oferta entre os vídeos
            k_offer += 1
        brief = Brief(mode=mode, angle=st.angulo, hook_idea=st.ideia_de_gancho, avoid_hooks=list(used_hooks),
                      preferences=preferences or [], layout=layout, offer_text=offer_text)
        script, draft, issues = write_script(product, offer, analysis, ordered, brief, llm)
        used_hooks.append(script.lines[0].text)
        results.append((st, script, issues, layout))
    return results
