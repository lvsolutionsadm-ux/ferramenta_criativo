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
from .edit.style import DEFAULT_STYLE, Style
from .jobs import JobReporter
from .media import vision
from .media.ffmpeg import Cancelled
from .models import Asset, AuthorizationStatus, Creative, Job, JobStatus, Offer, Product, Project, Voice
from .script import Script
from .storage import get_storage
from .voice.base import VoiceParams, VoiceSpec, get_provider
from .voice.narration import build_narration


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


def produce(job_id: str) -> None:
    rep = JobReporter(job_id)
    settings_ = get_settings()
    work = settings_.work_dir / job_id
    try:
        rep.start()
        with session_scope() as db:
            job = db.get(Job, job_id)
            if job.cancel_requested:
                raise Cancelled()
            creative = db.get(Creative, job.creative_id)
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

            # materiais: os escolhidos no projeto ou todos os autorizados do produto
            ids = cfg.get("asset_ids")
            q = select(Asset).where(Asset.kind == "video")
            q = q.where(Asset.id.in_(ids)) if ids else q.where(
                Asset.product_id == product.id, Asset.authorization_status == AuthorizationStatus.AUTHORIZED)
            assets = list(db.scalars(q))
            for a in assets:
                library.assert_usable(a)
            music = db.get(Asset, cfg["music_asset_id"]) if cfg.get("music_asset_id") else None
            if music is not None:
                library.assert_usable(music)

            voice = db.get(Voice, cfg["voice_id"]) if cfg.get("voice_id") else None
            if voice is None:
                raise ProductionError("nenhuma voz selecionada para a narração")
            voice_is_usable(voice)
            params = VoiceParams.from_dict({**(voice.default_params or {}), **(cfg.get("voice_params") or {})})
            voice_spec = VoiceSpec(voice.provider, voice.provider_voice_id, None, voice.language)
            ref_key = voice.reference_audio_key
            edit_style = cfg.get("edit_style", "natural")
            # Formato do vídeo: "legenda" (título + legenda), "oferta" (título + preço, sem legenda)
            # ou o padrão (selos de contexto + legenda).
            layout = cfg.get("layout")
            style = Style(**{**DEFAULT_STYLE.__dict__,
                             **{k: cfg[k] for k in ("caption_y", "caption_style") if k in cfg}})
            creative_id = creative.id

        work.mkdir(parents=True, exist_ok=True)
        storage = get_storage()
        if ref_key:
            voice_spec.reference_audio = storage.get_file(ref_key, work / f"voice_ref{Path(ref_key).suffix}")

        music_path = library.fetch_local(music, work) if music is not None else None
        if rep.should_cancel():
            raise Cancelled()

        provider = get_provider(voice_spec.provider)
        narration = build_narration(
            script, provider, voice_spec, params, work / "voz", should_cancel=rep.should_cancel,
            on_line=lambda i, n: rep.progress(f"gerando narração {i}/{n}", 0.05 + 0.4 * i / n),
        )

        rep.progress("montando cenas", 0.47)
        chosen = choose_sources(assets, narration.duration, int(cfg.get("max_sources", 1)))
        sources = {a.id: library.fetch_local(a, work) for a in chosen}
        visual = hint_embs = None
        hinted = {i: l.scene_hint for i, l in enumerate(script.lines) if l.scene_hint.strip()}
        if hinted and vision.available():
            rep.progress("analisando as imagens", 0.48)
            visual = {aid: vision.FrameIndex.build(path, work / f"frames_{aid}") for aid, path in sources.items()}
            embs = vision.embed_texts(list(hinted.values()))
            hint_embs = dict(zip(hinted.keys(), embs))
        spec = plan_edit(script, narration, {a.id: a for a in assets}, edit_style,
                         visual=visual, hint_embs=hint_embs, sources=chosen)

        rep.progress("gerando legendas", 0.5)
        chunks = chunk_captions(narration.lines, style)
        highlights = normalize_highlights([h for line in script.lines for h in line.highlight])
        overlays = render_overlays(
            title=script.title, badge=script.badge, chunks=chunks, highlights=highlights,
            duration=narration.duration, style=style, font_path=settings_.font_bold, out_dir=work / "overlays",
            line_timings=narration.lines,
            # com título no topo, os selos de contexto saem para não disputar espaço
            tags=None if layout in ("legenda", "oferta") else [l.tag for l in script.lines],
            callouts=[l.callout for l in script.lines],
            show_captions=layout != "oferta",
        )
        srt = write_srt(chunks, work / "legendas.srt")

        out = render_video(
            spec, sources, overlays, narration.path, work / "final.mp4", work / "render", style,
            music=music_path, should_cancel=rep.should_cancel,
            on_progress=lambda f: rep.progress("renderizando vídeo", 0.52 + 0.45 * f),
        )

        rep.progress("salvando arquivos", 0.98)
        base = f"creatives/{creative_id}"
        keys = {
            "output_key": storage.put_file(out, f"{base}/video.mp4"),
            "subtitles_key": storage.put_file(srt, f"{base}/legendas.srt"),
            "narration_key": storage.put_file(narration.path, f"{base}/narracao.wav"),
        }
        with session_scope() as db:
            c = db.get(Creative, creative_id)
            for k, v in keys.items():
                setattr(c, k, v)
            c.edit_spec = {**spec.as_dict(), "lines": [l.as_dict() for l in narration.lines],
                           "warnings": [i.as_dict() for i in issues],
                           "rendered_at": datetime.now(timezone.utc).isoformat()}
        rep.succeed()
    except Cancelled:
        rep.cancelled()
    except Exception as e:  # erro de processamento fica visível para o usuário
        rep.fail(f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def enqueue(creative_id: str) -> str:
    """Cria o job e envia para a fila (ou executa na hora, se EAGER_JOBS=1)."""
    with session_scope() as db:
        job = Job(creative_id=creative_id, status=JobStatus.QUEUED)
        db.add(job)
        db.flush()
        job_id = job.id
    if get_settings().eager_jobs:
        produce(job_id)
    else:
        from .worker import produce_task

        res = produce_task.delay(job_id)
        with session_scope() as db:
            db.get(Job, job_id).worker_task_id = res.id
    return job_id
