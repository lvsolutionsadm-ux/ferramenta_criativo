"""Copywriter: escreve o roteiro a partir das cenas reais do vídeo e da análise do produto.

O roteiro nasce do vídeo: cada fala é escrita para a cena que vai cobri-la, na ordem em que
as cenas acontecem. Assim a imagem sempre mostra o que a narração está dizendo.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from ..compliance import Issue, check_script, has_errors
from ..models import Asset, Product
from ..script import Script
from .llm import LLM, get_llm
from .principles import MODOS, PADRAO_EDICAO, PRINCIPIOS
from .product_analysis import describe_product


class DraftCallout(BaseModel):
    kind: str = Field(description="check, clock, label ou button")
    text: str


class DraftLine(BaseModel):
    texto: str
    papel: str = Field(description="hook, development, benefit, demo, offer ou cta")
    video: str = Field(description="rótulo do vídeo (V1, V2...)")
    cena: int = Field(description="número da cena que cobre esta fala")
    selo: str = Field(description="selo de contexto no topo, ou vazio para manter o anterior")
    elemento: DraftCallout | None = None
    destaque: str = Field(description="uma palavra da fala para destacar, ou vazio")
    fatos: list[int] = Field(description="índices dos fatos cadastrados que sustentam a fala")


class Draft(BaseModel):
    titulo: str = Field(description="título curto para o topo (até 32 caracteres), ou vazio se não for pedido")
    angulo: str
    tipo_gancho: str = Field(description="curiosidade, problema_solucao, beneficio, oferta ou demonstracao")
    estrategia: str = Field(description="em uma frase, por que este roteiro vende")
    falas: list[DraftLine]


@dataclass
class VideoContext:
    label: str
    asset: Asset

    def describe(self) -> str:
        a = self.asset
        an = a.analysis or {}
        lines = [f"{self.label}: {a.duration or 0:.1f}s. Produto visível: {an.get('produto_identificado', '?')}.",
                 f"Sequência: {an.get('sequencia', '-')}"]
        if an.get("problemas"):
            lines.append("Problemas: " + "; ".join(an["problemas"]))
        for i, sc in enumerate(a.scenes or []):
            flags = []
            if sc.get("quality") is not None:
                flags.append(f"qualidade {sc['quality']}")
            if "texto_na_tela" in sc.get("tags", []):
                flags.append("TEXTO NA TELA")
            if "fala" in sc.get("tags", []):
                flags.append("pessoa falando")
            lines.append(f"  cena {i}: {sc['start']:.1f}-{sc['end']:.1f}s | {sc.get('description', '')}"
                         + (f" ({', '.join(flags)})" if flags else ""))
        return "\n".join(lines)


@dataclass
class Brief:
    mode: str = "white"
    angle: str = ""
    hook_idea: str = ""
    avoid_hooks: list[str] = field(default_factory=list)
    preferences: list[str] = field(default_factory=list)
    instruction: str = ""
    base_script: dict | None = None  # versão anterior, quando é uma alteração
    layout: str | None = None        # "legenda", "oferta", "studio" ou None (selos + legenda)
    offer_text: str = ""             # texto de oferta que vai na tela (formato "oferta")
    # --- estúdio (dois vídeos enviados pelo usuário viram um anúncio) ---
    combine: bool = False            # usar e intercalar os dois vídeos
    title_on: bool = False           # a IA escreve um título curto
    manual_title: str = ""           # título digitado pelo usuário (tem prioridade)
    price_text: str = ""             # preço real informado (ex.: "R$ 89,90"); vazio = sem preço
    narration: bool = True           # False: a copy vira só texto na tela
    strategy: str = ""               # estratégia vinda da análise conjunta
    sequence_hint: str = ""          # sequência sugerida pela análise conjunta
    discard: list[tuple[str, int]] = field(default_factory=list)   # cenas a evitar (V1, 3)
    original_texts: list[str] = field(default_factory=list)        # falas/textos originais: proibido copiar


class CopyError(Exception):
    def __init__(self, message: str, issues: list[Issue] | None = None):
        super().__init__(message)
        self.issues = issues or []


def _has_condition(offer) -> bool:
    """Há alguma condição real cadastrada (preço visível, desconto, frete grátis ou condição escrita)?"""
    if offer is None:
        return False
    return bool(getattr(offer, "show_price", False) or getattr(offer, "discount_pct", None)
                or getattr(offer, "free_shipping", False) or (getattr(offer, "conditions", "") or "").strip())


def _prompt(product: Product, offer, analysis: dict, videos: list[VideoContext], brief: Brief,
            issues: list[Issue] | None) -> str:
    parts = [describe_product(product, offer)]
    if analysis:
        parts.append("Análise do produto:\n" + "\n".join(f"- {k}: {v}" for k, v in analysis.items()))
    parts.append("Vídeos disponíveis (use as cenas pelo número):\n" + "\n\n".join(v.describe() for v in videos))
    parts.append(MODOS.get(brief.mode, MODOS["white"]))
    if brief.angle:
        parts.append(f"Ângulo deste criativo: {brief.angle}")
    if brief.hook_idea:
        parts.append(f"Ideia de gancho: {brief.hook_idea}")
    if brief.avoid_hooks:
        parts.append("Ganchos já usados em outros criativos (não repita nem parafraseie):\n- " + "\n- ".join(brief.avoid_hooks))
    if brief.preferences:
        parts.append("Preferências do administrador (siga):\n- " + "\n- ".join(brief.preferences))
    if brief.base_script:
        parts.append("Versão anterior do roteiro (mantenha o que não foi pedido para mudar):\n" + str(brief.base_script))
    if brief.layout == "legenda":
        parts.append("Formato: título fixo no topo + legenda. Escreva um título curto e chamativo (até 32 caracteres) "
                     "ligado ao ângulo. Não use selos de contexto (deixe 'selo' vazio).")
    elif brief.layout == "oferta":
        parts.append(f"Formato: título fixo no topo + texto de oferta '{brief.offer_text}' logo abaixo, SEM legenda. "
                     "Escreva um título curto (até 32 caracteres). A narração deve citar essa oferta no CTA, com as mesmas "
                     "palavras/valores, sem inventar nada além disso. Não use selos (deixe 'selo' vazio).")
    elif brief.layout == "studio":
        parts.append(_studio_rules(brief))
    else:
        parts.append("Formato: selos de contexto no topo + legenda. Deixe 'titulo' vazio.")
    if brief.instruction:
        parts.append(f"Pedido do usuário: {brief.instruction}")
    if issues:
        parts.append("A versão anterior foi reprovada pela verificação de conformidade. Corrija:\n- "
                     + "\n- ".join(f"[{i.where}] {i.message}" for i in issues))
    parts.append(
        ("Escreva o roteiro usando os dois vídeos (V1 e V2) como uma produção única. "
         if brief.combine else
         "Escreva o roteiro. Use um único vídeo, a não ser que ele não tenha material suficiente. ")
        +
        "As falas seguem a ordem das cenas (números de cena crescentes) e cada fala descreve o que a sua cena mostra. "
        "Prefira cenas com qualidade alta, sem texto na tela e onde o produto aparece. "
        "Cada fala precisa caber na sua cena (cerca de 2,5 palavras por segundo). "
        "Dentro de cada vídeo, nunca volte para uma cena anterior: o número da cena daquele vídeo só cresce "
        "(pode repetir a mesma cena em falas seguidas). "
        "Cenas marcadas 'pessoa falando' ficam só no gancho ou no CTA. "
        "O selo também precisa combinar com o que a imagem mostra naquele momento "
        "(ex.: selo de painel só quando o painel aparece). "
        f"O roteiro inteiro precisa ter pelo menos {MIN_WORDS} palavras (18 a 25 s de narração). "
        "Só fale de funções que estão nos fatos cadastrados, mesmo que o vídeo pareça mostrar outra coisa "
        "(ex.: um controle na mão não autoriza falar de controle remoto). "
        + ("" if _has_condition(offer) else
           "Não há condição de oferta cadastrada: no CTA não use 'condição exclusiva', 'garanta já' nem nada "
           "que sugira promoção; convide a pessoa a conhecer ou ver mais."))
    return "\n\n".join(parts)


def _studio_rules(brief: Brief) -> str:
    rules = [
        "Este anúncio une dois vídeos do mesmo produto. Você decide a melhor sequência: pode abrir com a cena "
        "que mais chama atenção de qualquer um deles e intercalar V1 e V2 na demonstração, desde que a troca "
        "de vídeo faça sentido (mesma etapa da demonstração ou continuação natural da ação). "
        "Use os melhores momentos dos DOIS vídeos; não repita uma cena que mostra o mesmo que outra já usada.",
        "Estrutura da copy: gancho inicial forte -> desenvolvimento natural -> benefícios -> argumento de compra -> "
        "chamada para ação. Cada fala conversa com o que o consumidor está vendo naquele momento.",
        "A copy é 100% original. NÃO copie nem parafraseie de perto a narração original dos vídeos nem os textos "
        "escritos na imagem. Use o conteúdo só para entender o produto. Nada genérico: desperte desejo, "
        "curiosidade e interesse com detalhes concretos do que aparece na tela. Toda fala precisa de um "
        "detalhe concreto (uma ação, uma parte do produto ou um benefício específico); frases vazias como "
        "'resolve o seu problema' ou 'você precisa conhecer' são proibidas.",
        "Não use selos de contexto nem elementos de apoio: deixe 'selo' vazio e 'elemento' nulo.",
    ]
    if brief.strategy:
        rules.append(f"Estratégia definida na análise dos vídeos: {brief.strategy}")
    if brief.sequence_hint:
        rules.append(f"Sequência sugerida na análise (use como ponto de partida, não é obrigatória): {brief.sequence_hint}")
    if brief.discard:
        rules.append("Cenas a evitar (repetidas ou fracas): " + ", ".join(f"{v} cena {c}" for v, c in brief.discard))
    if brief.manual_title:
        rules.append(f"O título na tela já foi definido pelo usuário: '{brief.manual_title}'. Repita-o em 'titulo'.")
    elif brief.title_on:
        rules.append("Escreva em 'titulo' um título curto e chamativo (até 32 caracteres), ligado ao produto e à copy, "
                     "sem preço e sem exagero.")
    else:
        rules.append("Sem título na tela: deixe 'titulo' vazio.")
    if brief.price_text:
        rules.append(f"O preço real é {brief.price_text}. Cite este valor exatamente assim, uma vez, no argumento de "
                     "compra ou no CTA. Não invente desconto, parcelamento, frete ou preço anterior.")
    else:
        rules.append("Não mencione preço, desconto ou valores.")
    if not brief.narration:
        rules.append("Não haverá narração: as falas aparecem como texto na tela. Frases curtas (3 a 7 palavras).")
    return "\n".join(rules)


def draft_to_script(draft: Draft, videos: list[VideoContext], mode: str, brief: Brief | None = None) -> Script:
    by_label = {v.label: v.asset for v in videos}
    lines = []
    for f in draft.falas:
        asset = by_label.get(f.video.strip().upper())
        line = {"text": f.texto, "role": f.papel if f.papel in
                {"hook", "development", "benefit", "demo", "offer", "cta"} else "development",
                "tag": f.selo, "highlight": [f.destaque] if f.destaque else [], "fact_refs": f.fatos}
        if f.elemento and f.elemento.kind in {"check", "clock", "label", "button"}:
            line["callout"] = {"kind": f.elemento.kind, "text": f.elemento.text}
        if asset is not None and 0 <= f.cena < len(asset.scenes or []):
            sc = asset.scenes[f.cena]
            line.update(asset_id=asset.id, source_in=float(sc["start"]), source_out=float(sc["end"]),
                        scene_hint=sc.get("description", "")[:120])
        lines.append(line)
    layout = brief.layout if brief else None
    title = draft.titulo.strip() if layout in ("legenda", "oferta") else ""
    badge = brief.offer_text if (brief and layout == "oferta") else ""
    if layout == "studio":
        title = brief.manual_title.strip() or (draft.titulo.strip() if brief.title_on else "")
        for line in lines:
            line.pop("callout", None)
    if layout in ("legenda", "oferta", "studio"):
        for line in lines:
            line["tag"] = ""
    return Script(angle=draft.angulo, mode=mode, title=title, badge=badge, lines=lines)


# ~2,4 palavras por segundo na voz padrão: 42 palavras dão cerca de 18 s, o mínimo do padrão de edição.
MIN_WORDS = 42


def structure_issues(draft: Draft, videos: list[VideoContext], has_offer_condition: bool,
                     min_words: int | None = None, text_on_screen_ok: bool = False) -> list[Issue]:
    """Regras do padrão de edição que a conformidade não vê: ordem das cenas e cenas impróprias."""
    by_label = {v.label: v.asset for v in videos}
    issues: list[Issue] = []
    last: dict[str, int] = {}
    for k, f in enumerate(draft.falas):
        where = f"line {k + 1}"
        label = f.video.strip().upper()
        asset = by_label.get(label)
        scenes = (asset.scenes or []) if asset is not None else []
        if not 0 <= f.cena < len(scenes):
            issues.append(Issue("error", where, f"cena {f.cena} não existe em {label}"))
            continue
        if f.cena < last.get(label, -1):
            issues.append(Issue("error", where, (
                f"cena {f.cena} vem antes da cena {last[label]} usada na fala anterior: as falas precisam seguir "
                "a ordem das cenas do vídeo (números de cena crescentes)")))
        last[label] = max(last.get(label, -1), f.cena)
        tags = scenes[f.cena].get("tags", [])
        if "texto_na_tela" in tags:
            issues.append(Issue("warning" if text_on_screen_ok else "error", where,
                                f"cena {f.cena} tem texto queimado na imagem; use outra cena"))
        if "fala" in tags and f.papel not in {"hook", "cta", "offer"}:
            issues.append(Issue("error", where, (
                f"cena {f.cena} mostra uma pessoa falando para a câmera; só serve para gancho ou CTA, "
                "nunca para demonstrar algo")))
        if not has_offer_condition and "condi" in f.selo.lower():
            issues.append(Issue("error", where, (
                "não há condição de oferta cadastrada; não use selo de 'condição exclusiva' ou parecido")))
    min_words = MIN_WORDS if min_words is None else min_words
    words = sum(len(f.texto.split()) for f in draft.falas)
    if words < min_words:
        issues.append(Issue("error", "script", (
            f"o roteiro tem {words} palavras e fica com menos de 18 s de narração; escreva pelo menos "
            f"{min_words} palavras no total (6 a 9 falas), sem enrolação")))
    for k, f in enumerate(draft.falas):
        if len([w for w in f.selo.split() if any(ch.isalnum() for ch in w)]) > 3:
            issues.append(Issue("error", f"line {k + 1}", f"selo '{f.selo}' tem mais de 3 palavras"))
    return issues


def _words(text: str) -> list[str]:
    import re
    import unicodedata

    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", t)


def copied_passages(text: str, originals: list[str], n: int = 5) -> list[str]:
    """Trechos de n palavras seguidas que a copy nova repete da narração/texto original."""
    orig = set()
    for o in originals:
        w = _words(o)
        orig.update(tuple(w[i:i + n]) for i in range(len(w) - n + 1))
    w = _words(text)
    return [" ".join(g) for g in (tuple(w[i:i + n]) for i in range(len(w) - n + 1)) if g in orig]


# Frases que não dizem nada sobre o produto: o usuário pediu copy sem texto genérico.
GENERIC = ["resolve o seu problema", "resolve seu problema", "voce precisa conhecer", "produto incrivel",
           "vai mudar sua vida", "nao perca essa", "o melhor produto", "simplesmente incrivel", "e perfeito para voce",
           "solucao perfeita", "nao fique de fora"]


def studio_issues(draft: Draft, videos: list[VideoContext], brief: Brief) -> list[Issue]:
    """Regras do estúdio: copy original, sem frase genérica, cenas descartadas e uso dos dois vídeos."""
    issues: list[Issue] = []
    for k, f in enumerate(draft.falas):
        norm = " ".join(_words(f.texto))
        hit = next((g for g in GENERIC if g in norm), None)
        if hit:
            issues.append(Issue("error", f"line {k + 1}", (
                f"frase genérica ('{hit}'); diga algo concreto que a cena mostra ou um benefício específico")))
    if brief.original_texts:
        for k, f in enumerate(draft.falas):
            copied = copied_passages(f.texto, brief.original_texts)
            if copied:
                issues.append(Issue("error", f"line {k + 1}", (
                    f"a fala repete a narração/texto original dos vídeos ('{copied[0]}'); escreva com palavras próprias")))
    discard = {(v.upper(), c) for v, c in brief.discard}
    for k, f in enumerate(draft.falas):
        if (f.video.strip().upper(), f.cena) in discard:
            issues.append(Issue("error", f"line {k + 1}", f"{f.video} cena {f.cena} foi marcada para evitar (repetida ou fraca)"))
    if brief.combine and len(videos) > 1:
        used = {f.video.strip().upper() for f in draft.falas}
        usable = [v for v in videos if len([i for i in range(len(v.asset.scenes or []))
                                            if (v.label, i) not in discard]) > 0]
        missing = [v.label for v in usable if v.label not in used]
        if missing:
            issues.append(Issue("error", "script", (
                f"o roteiro não usa {', '.join(missing)}; aproveite os melhores momentos dos dois vídeos")))
    return issues


def write_script(product: Product, offer, analysis: dict, videos: list[VideoContext], brief: Brief,
                 llm: LLM | None = None, max_attempts: int = 3) -> tuple[Script, Draft, list[Issue]]:
    if not videos:
        raise CopyError("nenhum vídeo autorizado e analisado para este produto")
    llm = llm or get_llm()
    system = PRINCIPIOS + "\n" + PADRAO_EDICAO + "\nTarefa: escrever o roteiro de um criativo a partir das cenas do vídeo."
    issues: list[Issue] | None = None
    for _ in range(max_attempts):
        draft = llm.structured(system, [{"type": "text", "text": _prompt(product, offer, analysis, videos, brief, issues)}],
                               Draft, effort="high")
        script = draft_to_script(draft, videos, brief.mode, brief)
        issues = check_script(script, product, offer) + structure_issues(
            draft, videos, _has_condition(offer), min_words=(MIN_WORDS if brief.narration else 18),
            text_on_screen_ok=brief.combine)
        if brief.layout == "studio":
            issues += studio_issues(draft, videos, brief)
        if not has_errors(issues):
            return script, draft, issues
    raise CopyError("a copy não passou na verificação de conformidade", issues)
