"""Estúdio: dois vídeos enviados pelo usuário viram um único anúncio.

Etapas mostradas na interface (Job.stage):
1. Analisando vídeos      -> cada vídeo é dividido em cenas e descrito pela IA (visão)
2. Selecionando cenas     -> análise conjunta: mesmo produto? características, cenas repetidas, melhores ganchos
3. Criando copy           -> copy original no estilo escolhido, ligada às cenas, conferida (preço, promessas, cópia)
4. Gerando narração       -> voz da biblioteca (ou texto na tela, se a narração estiver desligada)
5. Sincronizando legendas
6. Editando vídeo         -> cortes nas cenas escolhidas, intercalando os dois vídeos
7. Renderizando resultado -> MP4 1080x1920 (9:16) para TikTok e Kwai

Ações depois do resultado: nova versão (outro ângulo), refazer copy (com pedido opcional),
alterar narração (outra voz, mesma copy) e ajustes (título, legenda, preço...).
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from sqlalchemy import select

from . import library
from .config import get_settings
from .db import session_scope
from .intel.combined_analysis import CombinedAnalysis, analyze_pair, facts_from
from .intel.copywriter import Brief, VideoContext, write_script
from .intel.video_analysis import analyze_video, scenes_for_asset
from .jobs import JobReporter
from .media.ffmpeg import Cancelled
from .models import Asset, AssetOrigin, Creative, Job, JobStatus, Offer, Product, Project
from .pipeline import effective_offer, render_creative

STAGES = ["Analisando vídeos", "Selecionando cenas", "Criando copy", "Gerando narração",
          "Sincronizando legendas", "Editando vídeo", "Renderizando resultado"]

COPY_MODES = {"white", "moderado", "agressivo"}
# Configurações do estúdio e seus valores padrão.
DEFAULTS = {
    "copy_mode": "moderado",
    "title_on": True, "title_text": "",
    "narration_on": True, "voice_id": None,
    "captions_on": True,
    "price_on": False, "price_text": "",
    "music_asset_id": None,
}
# Mudanças que exigem escrever a copy de novo (as outras só renderizam outra vez).
COPY_KEYS = {"copy_mode", "narration_on", "title_on"}


class StudioError(Exception):
    pass


# ---------- preço ----------

_PRICE_RE = re.compile(r"^\s*(?:r\$)?\s*([0-9]{1,3}(?:\.[0-9]{3})*(?:,[0-9]{1,2})?|[0-9]+(?:[.,][0-9]{1,2})?)\s*$", re.I)


def parse_price(text: str) -> float:
    m = _PRICE_RE.match(text or "")
    if not m:
        raise StudioError("preço inválido; use o formato R$ 89,90")
    raw = m.group(1)
    if "," in raw:
        value = float(raw.replace(".", "").replace(",", "."))
    elif raw.count(".") == 1 and len(raw.split(".")[1]) <= 2:
        value = float(raw)
    else:
        value = float(raw.replace(".", ""))
    if value <= 0:
        raise StudioError("o preço precisa ser maior que zero")
    return value


def format_price(value: float) -> str:
    inteiro, cent = f"{value:,.2f}".split(".")
    return f"R$ {inteiro.replace(',', '.')},{cent}"


def normalize_settings(raw: dict) -> dict:
    out = {**DEFAULTS, **{k: v for k, v in (raw or {}).items() if k in DEFAULTS or k in ("product_name", "product_notes")}}
    if out["copy_mode"] not in COPY_MODES:
        raise StudioError("estilo de copy inválido (use white, moderado ou agressivo)")
    for k in ("title_on", "narration_on", "captions_on", "price_on"):
        out[k] = bool(out[k])
    out["title_text"] = (out.get("title_text") or "").strip()[:60]
    if out["price_on"]:
        out["price_text"] = format_price(parse_price(out.get("price_text", "")))
    else:
        out["price_text"] = ""
    return out


def _set_offer(db, product: Product, settings: dict) -> None:
    """A oferta do produto reflete só o que o usuário informou: o preço (se ligado). Nada é inventado."""
    for o in product.offers:
        o.active = False
    price = parse_price(settings["price_text"]) if settings.get("price_on") else None
    db.add(Offer(product_id=product.id, active=True, show_price=price is not None, promo_price=price))


# ---------- criação ----------

def create_production(asset_ids: list[str], settings: dict) -> tuple[str, str]:
    """Cria produto, projeto e a tarefa do estúdio. Retorna (project_id, job_id)."""
    if len(asset_ids) != 2 or asset_ids[0] == asset_ids[1]:
        raise StudioError("envie exatamente dois vídeos diferentes")
    settings = normalize_settings(settings)
    with session_scope() as db:
        assets = [db.get(Asset, a) for a in asset_ids]
        if any(a is None or a.kind != "video" for a in assets):
            raise StudioError("vídeo não encontrado; envie de novo")
        for a in assets:
            library.assert_usable(a)
        name = (settings.get("product_name") or "").strip()
        product = Product(name=name or "Produto", description=(settings.get("product_notes") or "").strip())
        db.add(product)
        db.flush()
        _set_offer(db, product, settings)
        project = Project(product_id=product.id, name=name or "Novo criativo", kind="studio",
                          settings={**settings, "layout": "studio", "asset_ids": asset_ids, "max_sources": 2})
        db.add(project)
        db.flush()
        job = Job(project_id=project.id, kind="studio", params={"action": "criar"}, status=JobStatus.QUEUED)
        db.add(job)
        db.flush()
        project_id, job_id = project.id, job.id
    from .runner import submit

    submit("studio", job_id)
    return project_id, job_id


def revise(creative_id: str, action: str, instruction: str = "", overrides: dict | None = None) -> str:
    """Nova versão a partir de um criativo pronto. Retorna o id da tarefa."""
    if action not in {"nova_versao", "refazer_copy", "alterar_narracao", "ajustes"}:
        raise StudioError("ação desconhecida")
    with session_scope() as db:
        c = db.get(Creative, creative_id)
        if c is None:
            raise StudioError("criativo não encontrado")
        job = Job(project_id=c.project_id, kind="studio", status=JobStatus.QUEUED,
                  params={"action": action, "base_creative_id": creative_id,
                          "instruction": (instruction or "").strip()[:500], "overrides": overrides or {}})
        db.add(job)
        db.flush()
        job_id = job.id
    from .runner import submit

    submit("studio", job_id)
    return job_id


def confirm(project_id: str) -> str:
    """O usuário decidiu produzir mesmo com os vídeos sem relação clara."""
    with session_scope() as db:
        p = db.get(Project, project_id)
        if p is None:
            raise StudioError("produção não encontrada")
        job = Job(project_id=project_id, kind="studio", params={"action": "criar", "force": True},
                  status=JobStatus.QUEUED)
        db.add(job)
        db.flush()
        job_id = job.id
    from .runner import submit

    submit("studio", job_id)
    return job_id


# ---------- tarefa ----------

def _labels(assets: list[Asset]) -> list[VideoContext]:
    return [VideoContext(f"V{k + 1}", a) for k, a in enumerate(assets)]


def run_studio(job_id: str) -> None:
    rep = JobReporter(job_id)
    work = get_settings().work_dir / job_id
    try:
        rep.start()
        _run(job_id, rep, work)
    except Cancelled:
        rep.cancelled()
    except Exception as e:
        rep.fail(_friendly(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _friendly(e: Exception) -> str:
    from .intel.copywriter import CopyError
    from .intel.llm import LLMError

    if isinstance(e, LLMError):
        return f"Inteligência artificial: {e}"
    if isinstance(e, CopyError):
        detail = "; ".join(f"[{i.where}] {i.message}" for i in e.issues if i.level == "error")[:800]
        return f"A copy não passou na verificação depois de 3 tentativas. {detail}"
    if isinstance(e, ModuleNotFoundError):
        return (f"Falta instalar um componente: {e.name}. Veja a aba Painel > Status da instalação.")
    return f"{type(e).__name__}: {e}"


def _run(job_id: str, rep: JobReporter, work: Path) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        params = dict(job.params or {})
        project = db.get(Project, job.project_id)
        settings = dict(project.settings or {})
        ids = settings["asset_ids"]
        assets = [db.get(Asset, a) for a in ids]
        product = db.get(Product, project.product_id)
        _ = product.offers
        project_id, product_id = project.id, product.id
        combined = dict(project.analysis or {})
        base = db.get(Creative, params["base_creative_id"]) if params.get("base_creative_id") else None
        base_script = dict(base.script) if base else None
        base_settings = dict(base.settings or {}) if base else {}
        previous_hooks = [c.script["lines"][0]["text"] for c in project.creatives if c.script.get("lines")]
        next_slot = max((c.slot for c in project.creatives), default=0) + 1
    action = params.get("action", "criar")
    overrides = params.get("overrides") or {}
    cfg = {**settings, **{k: v for k, v in base_settings.items() if k in DEFAULTS}}
    if overrides:
        cfg = {**cfg, **normalize_settings({**{k: cfg.get(k) for k in DEFAULTS}, **overrides})}
    # a oferta do produto sempre reflete as configurações desta versão
    with session_scope() as db:
        _set_offer(db, db.get(Product, product_id), cfg)

    need_copy = action in ("criar", "nova_versao", "refazer_copy") or base_script is None
    if action == "ajustes" and base_script is not None:
        changed = {k for k in COPY_KEYS if overrides.get(k, base_settings.get(k, settings.get(k))) !=
                   base_settings.get(k, settings.get(k))}
        mentions_price = any("r$" in l["text"].lower() for l in base_script["lines"])
        need_copy = bool(changed) or (mentions_price and not cfg.get("price_on")) or \
            (mentions_price and cfg.get("price_text") != base_settings.get("price_text", settings.get("price_text")))

    work.mkdir(parents=True, exist_ok=True)
    lo = 0.45 if need_copy else 0.05
    if need_copy:
        # 1. cada vídeo: cenas e descrição (fica guardado; versões seguintes reaproveitam)
        for k, a in enumerate(assets):
            if rep.should_cancel():
                raise Cancelled()
            if a.analysis and a.analysis.get("produto_identificado") is not None:
                continue
            rep.progress(f"analisando o vídeo {k + 1} de {len(assets)}", 0.02 + 0.12 * k, stage=1)
            hint = settings.get("product_name") or "não informado (identifique pelo vídeo)"
            result = analyze_video(library.fetch_local(a, work), a.duration or 0.0, hint)
            a.analysis, a.scenes = result.model_dump(exclude={"cenas"}), scenes_for_asset(result)
            with session_scope() as db:
                row = db.get(Asset, a.id)
                row.analysis, row.scenes = a.analysis, a.scenes

        # 2. os dois juntos: relação, características reais, cenas a evitar, estratégia
        if not combined:
            rep.progress("comparando os dois vídeos e escolhendo as melhores cenas", 0.28, stage=2)
            pair = [(f"V{k + 1}", a, library.fetch_local(a, work)) for k, a in enumerate(assets)]
            ca = analyze_pair(pair, settings.get("product_name", ""), settings.get("product_notes", ""))
            combined = ca.model_dump()
            with session_scope() as db:
                db.get(Project, project_id).analysis = combined
                p = db.get(Product, product_id)
                p.facts = facts_from(ca, settings.get("product_notes", ""))
                p.category = ca.categoria
                p.target_audience = ca.publico
                if not settings.get("product_name"):
                    p.name = ca.produto[:200]
                    db.get(Project, project_id).name = ca.produto[:200]
        ca = CombinedAnalysis.model_validate(combined)
        if not ca.mesmo_produto and not params.get("force"):
            with session_scope() as db:
                j = db.get(Job, job_id)
                j.result = {"needs_confirmation": True, "reason": ca.relacao}
            rep.progress("os vídeos parecem não ter relação: aguardando sua confirmação", 0.3, stage=2)
            rep.succeed()
            with session_scope() as db:
                db.get(Job, job_id).step = "aguardando confirmação"
            return

        # 3. copy original
        if rep.should_cancel():
            raise Cancelled()
        rep.progress("criando a estratégia e a copy", 0.34, stage=3)
        with session_scope() as db:
            product = db.get(Product, product_id)
            _ = product.offers
            offer = effective_offer(product, {"show_price": True})
            assets = [db.get(Asset, a) for a in ids]
        label_of = {a.id: f"V{k + 1}" for k, a in enumerate(assets)}
        discard = [(r.video.strip().upper(), r.cena) for r in ca.descartar]
        brief = Brief(
            mode=cfg["copy_mode"], layout="studio", combine=True,
            title_on=cfg["title_on"], manual_title=cfg.get("title_text", ""),
            price_text=cfg["price_text"] if cfg.get("price_on") else "",
            narration=cfg["narration_on"], strategy=ca.estrategia, sequence_hint=ca.sequencia_sugerida,
            discard=discard, original_texts=ca.falas_originais,
            avoid_hooks=previous_hooks if action == "nova_versao" else [],
            angle="um ângulo de venda diferente dos anteriores" if action == "nova_versao" else "",
            base_script=base_script if action in ("refazer_copy", "ajustes") else None,
            instruction=params.get("instruction", "") or
            ("Reescreva a copy com outras palavras e outro gancho." if action == "refazer_copy" else ""),
        )
        analysis_for_copy = {"o que acontece": ca.o_que_acontece, "benefícios": "; ".join(ca.beneficios),
                             "público": ca.publico, "relação entre os vídeos": ca.relacao}
        script, draft, issues = write_script(product, offer, analysis_for_copy, _labels(assets), brief)
        script_dict = script.model_dump(mode="json")
        strategy = {"estrategia": draft.estrategia, "angulo": draft.angulo, "gancho": draft.tipo_gancho}
        warnings = [i.as_dict() for i in issues]
        avoid_scenes = [[a.id, c] for a in assets for (lbl, c) in discard if label_of[a.id] == lbl]
    else:
        script_dict = dict(base_script)
        if "title_text" in overrides or "title_on" in overrides:
            script_dict["title"] = cfg.get("title_text") or (script_dict.get("title") if cfg.get("title_on") else "")
            if not cfg.get("title_on"):
                script_dict["title"] = ""
        strategy = base_settings.get("strategy", {})
        warnings = base_settings.get("warnings", [])
        avoid_scenes = base_settings.get("avoid_scenes", [])

    # cria a versão
    snapshot = {k: cfg.get(k) for k in DEFAULTS}
    with session_scope() as db:
        version = 1
        parent_id = None
        slot = next_slot
        if base is not None:
            parent_id, slot = base.id, base.slot
            version = max((c.version for c in db.get(Project, project_id).creatives if c.slot == base.slot),
                          default=0) + 1
        c = Creative(project_id=project_id, parent_id=parent_id, slot=slot, version=version,
                     angle=script_dict.get("angle", ""), script=script_dict,
                     settings={**snapshot, "action": action, "strategy": strategy, "warnings": warnings,
                               "avoid_scenes": avoid_scenes,
                               "instruction": params.get("instruction", "")})
        db.add(c)
        db.flush()
        creative_id = c.id
        db.get(Job, job_id).creative_id = creative_id

    # 4 a 7. narração, legendas, edição e render
    render_creative(creative_id, rep, work, lo=lo, hi=1.0)
    with session_scope() as db:
        db.get(Job, job_id).result = {"creative_id": creative_id}
    rep.succeed()


def production_assets(db, project: Project) -> list[Asset]:
    ids = (project.settings or {}).get("asset_ids", [])
    rows = {a.id: a for a in db.scalars(select(Asset).where(Asset.id.in_(ids)))}
    return [rows[i] for i in ids if i in rows]


def import_user_video(db, src: Path, filename: str) -> Asset:
    """Vídeo enviado pelo usuário no estúdio (material próprio, declarado por ele no envio)."""
    return library.import_file(
        db, src, filename, AssetOrigin.USER_UPLOAD,
        authorized_by="usuário da plataforma",
        authorization_note="enviado pelo próprio usuário, que declarou ter direito de uso do material",
    )
