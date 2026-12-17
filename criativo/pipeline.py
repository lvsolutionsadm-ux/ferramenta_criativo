"""Pipeline de produção de um criativo: roteiro -> narração -> cenas -> legendas -> render."""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select

from . import library
from .compliance import check_script, has_errors
from .config import get_settings
from .db import session_scope
from .edit.overlays import chunk_captions, normalize_highlights, render_overlays, write_srt
from .edit.planner import choose_sources, plan_edit
from .edit.render import render_video
from .edit.style import DEFAULT_STYLE, STUDIO_STYLE, Style
from .jobs import JobReporter
from .media import vision
from .media.ffmpeg import Cancelled
from .models import Asset, AuthorizationStatus, Creative, Job, JobStatus, Offer, Product, Project, Voice
from .script import Script
from .storage import get_storage
from .voice.base import VoiceParams, VoiceSpec, get_provider
from .voice.narration import build_narration, build_silent_narration


class ProductionError(Exception):
    pass


def effective_settings(project: Project, creative: Creative) -> dict:
    s = dict(project.settings or {})
    s.update(creative.settings or {})
    return s


def effective_offer(product: Product, settings: dict):
    offer = next((o for o in product.offers if o.active), None)
    if offer is None:
        return None
    view = SimpleNamespace(**{c.name: getattr(offer, c.name) for c in Offer.__table__.columns})
    # o projeto pode esconder o preço, mas nunca exibir um preço que a oferta não tem
    view.show_price = bool(offer.show_price) and bool(settings.get("show_price", True))
    return view


def voice_is_usable(voice: Voice) -> None:
    if not voice.active:
        raise ProductionError(f"a voz '{voice.name}' está desativada")
    if voice.reference_audio_key and not (voice.consent_holder and voice.consent_at):
        raise ProductionError(
            f"a voz '{voice.name}' usa áudio de referência sem consentimento registrado do titular"
        )


def default_voice(db) -> Voice | None:
    voices = list(db.scalars(select(Voice).where(Voice.active.is_(True)).order_by(Voice.created_at)))
    return next((v for v in voices if v.is_default), voices[0] if voices else None)


def produce(job_id: str) -> None:
    rep = JobReporter(job_id)
    work = get_settings().work_dir / job_id
    try:
        rep.start()
        with session_scope() as db:
            job = db.get(Job, job_id)
            if job.cancel_requested:
                raise Cancelled()
            creative_id = job.creative_id
        render_creative(creative_id, rep, work)
        rep.succeed()
    except Cancelled:
        rep.cancelled()
    except Exception as e:  # erro de processamento fica visível para o usuário
        rep.fail(f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _scene_index(asset: Asset, t: float | None) -> int | None:
    if t is None:
        return None
    for i, sc in enumerate(asset.scenes or []):
        if abs(float(sc["start"]) - t) < 0.05:
            return i
    return None


def _price_start(script: Script, narration) -> float | None:
    for i, line in enumerate(script.lines):
        if "r$" in line.text.lower():
            return narration.lines[i].start
    for i, line in enumerate(script.lines):
        if line.role.value in ("offer", "cta"):
            return narration.lines[i].start
    return None


def render_creative(creative_id: str, rep: JobReporter, work: Path, lo: float = 0.0, hi: float = 1.0) -> None:
    """Narração -> cenas -> legendas -> render de um criativo já escrito. Atualiza o progresso de lo a hi."""
    settings_ = get_settings()

    def at(f: float) -> float:
        return lo + (hi - lo) * f

    with session_scope() as db:
        creative = db.get(Creative, creative_id)
        project = db.get(Project, creative.project_id)
        product = db.get(Product, project.product_id)
        _ = product.offers
        cfg = effective_settings(project, creative)
        offer = effective_offer(product, cfg)
        script = Script.model_validate(creative.script)

        issues = check_script(script, product, offer)
        if has_errors(issues):
            raise ProductionError("a copy tem problemas: " + "; ".join(
                f"[{i.where}] {i.message}" for i in issues if i.level == "error"))

        # Formato: "studio" (dois vídeos enviados, título/legenda/preço opcionais),
        # "legenda" (título + legenda), "oferta" (título + preço, sem legenda) ou o padrão (selos + legenda).
        layout = cfg.get("layout")
        studio = layout == "studio"
        # materiais: os escolhidos no projeto ou todos os autorizados do produto
        ids = cfg.get("asset_ids")
        q = select(Asset).where(Asset.kind == "video")
        q = q.where(Asset.id.in_(ids)) if ids else q.where(
            Asset.product_id == product.id, Asset.authorization_status == AuthorizationStatus.AUTHORIZED)
        assets = list(db.scalars(q))
        if ids:
            assets.sort(key=lambda a: ids.index(a.id))
        for a in assets:
            library.assert_usable(a)
        music = db.get(Asset, cfg["music_asset_id"]) if cfg.get("music_asset_id") else None
        if music is not None:
            library.assert_usable(music)

        narration_on = bool(cfg.get("narration_on", True))
        voice = None
        if narration_on:
            voice = db.get(Voice, cfg["voice_id"]) if cfg.get("voice_id") else (default_voice(db) if studio else None)
            if voice is None:
                raise ProductionError("nenhuma voz selecionada para a narração (cadastre uma voz na aba Vozes)")
            voice_is_usable(voice)
            params = VoiceParams.from_dict({**(voice.default_params or {}), **(cfg.get("voice_params") or {})})
            voice_spec = VoiceSpec(voice.provider, voice.provider_voice_id, None, voice.language)
            ref_key = voice.reference_audio_key
            voice_id = voice.id
        else:
            ref_key, voice_id = None, None
        edit_style = cfg.get("edit_style", "natural")
        captions_on = bool(cfg.get("captions_on", layout != "oferta"))
        price_text = (cfg.get("price_text") or "").strip() if cfg.get("price_on") else ""
        base_style = STUDIO_STYLE if studio else DEFAULT_STYLE
        style = Style(**{**base_style.__dict__,
                         **{k: cfg[k] for k in ("caption_y", "caption_style") if k in cfg}})
        sequence = None
        avoid = None
        if studio:
            by_id = {a.id: a for a in assets}
            sequence = []
            for line in script.lines:
                a = by_id.get(line.asset_id or "")
                idx = _scene_index(a, line.source_in) if a is not None else None
                if idx is not None:
                    sequence.append((a.id, idx))
            avoid = {(aid, int(i)) for aid, i in cfg.get("avoid_scenes", [])}

    work.mkdir(parents=True, exist_ok=True)
    storage = get_storage()
    music_path = library.fetch_local(music, work) if music is not None else None
    if rep.should_cancel():
        raise Cancelled()

    if narration_on:
        if ref_key:
            voice_spec.reference_audio = storage.get_file(ref_key, work / f"voice_ref{Path(ref_key).suffix}")
        provider = get_provider(voice_spec.provider)
        narration = build_narration(
            script, provider, voice_spec, params, work / "voz", should_cancel=rep.should_cancel,
            on_line=lambda i, n: rep.progress(f"gerando narração {i}/{n}", at(0.05 + 0.4 * i / n), stage=4),
        )
    else:
        rep.progress("calculando o tempo de cada texto", at(0.3), stage=4)
        narration = build_silent_narration(script, work / "voz")

    rep.progress("sincronizando legendas", at(0.46), stage=5)
    chunks = chunk_captions(narration.lines, style)
    highlights = normalize_highlights([h for line in script.lines for h in line.highlight])
    overlays = render_overlays(
        title=script.title, badge=script.badge, chunks=chunks, highlights=highlights,
        duration=narration.duration, style=style, font_path=settings_.font_bold, out_dir=work / "overlays",
        line_timings=narration.lines,
        # com título no topo, os selos de contexto saem para não disputar espaço
        tags=None if layout in ("legenda", "oferta", "studio") else [l.tag for l in script.lines],
        callouts=None if studio else [l.callout for l in script.lines],
        show_captions=captions_on,
        price=price_text, price_start=_price_start(script, narration) if price_text else None,
    )
    srt = write_srt(chunks, work / "legendas.srt")

    rep.progress("montando as cenas", at(0.48), stage=6)
    if studio:
        chosen = assets
    else:
        chosen = choose_sources(assets, narration.duration, int(cfg.get("max_sources", 1)))
    sources = {a.id: library.fetch_local(a, work) for a in chosen}
    visual = hint_embs = None
    hinted = {i: l.scene_hint for i, l in enumerate(script.lines) if l.scene_hint.strip()}
    if hinted and vision.available():
        rep.progress("analisando as imagens", at(0.49), stage=6)
        visual = {aid: vision.FrameIndex.build(path, work / f"frames_{aid}") for aid, path in sources.items()}
        embs = vision.embed_texts(list(hinted.values()))
        hint_embs = dict(zip(hinted.keys(), embs))
    spec = plan_edit(script, narration, {a.id: a for a in assets}, edit_style,
                     visual=visual, hint_embs=hint_embs, sources=chosen, sequence=sequence, avoid=avoid)

    out = render_video(
        spec, sources, overlays, narration.path, work / "final.mp4", work / "render", style,
        music=music_path, should_cancel=rep.should_cancel, silent_narration=not narration_on,
        on_progress=lambda f: rep.progress("editando o vídeo" if f < 0.7 else "renderizando o resultado",
                                           at(0.52 + 0.45 * f), stage=6 if f < 0.7 else 7),
    )

    rep.progress("salvando arquivos", at(0.98), stage=7)
    base = f"creatives/{creative_id}"
    keys = {
        "output_key": storage.put_file(out, f"{base}/video.mp4"),
        "subtitles_key": storage.put_file(srt, f"{base}/legendas.srt"),
        "narration_key": storage.put_file(narration.path, f"{base}/narracao.wav") if narration_on else None,
    }
    try:
        from .media.ffmpeg import thumbnail

        storage.put_file(thumbnail(out, work / "capa.jpg", at=min(1.0, narration.duration / 3)), f"{base}/capa.jpg")
    except Exception:
        pass  # a capa é só conveniência da galeria
    with session_scope() as db:
        c = db.get(Creative, creative_id)
        for k, v in keys.items():
            setattr(c, k, v)
        c.edit_spec = {**spec.as_dict(), "lines": [l.as_dict() for l in narration.lines],
                       "warnings": [i.as_dict() for i in issues], "voice_id": voice_id,
                       "rendered_at": datetime.now(timezone.utc).isoformat()}


def enqueue(creative_id: str) -> str:
    """Cria o job e envia para a fila (ou executa na hora, se EAGER_JOBS=1)."""
    with session_scope() as db:
        job = Job(creative_id=creative_id, status=JobStatus.QUEUED)
        db.add(job)
        db.flush()
        job_id = job.id
    from .runner import submit

    submit("produce", job_id)
    return job_id
