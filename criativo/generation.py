"""Tarefa de geração: analisa produto e vídeos, planeja N estratégias, escreve os roteiros
e (opcionalmente) já envia cada criativo para produção."""
from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy import select

from . import library
from .config import get_settings
from .db import session_scope
from .intel.copywriter import VideoContext
from .intel.product_analysis import analyze_product
from .intel.variations import generate_variations
from .intel.video_analysis import analyze_video, scenes_for_asset
from .jobs import JobReporter
from .media.ffmpeg import Cancelled
from .models import Asset, AuthorizationStatus, Creative, Job, JobStatus, Product, Project
from .pipeline import effective_offer


def ensure_product_analysis(db, product: Product, offer) -> dict:
    if not product.analysis:
        product.analysis = analyze_product(product, offer).model_dump()
    return product.analysis


def ensure_video_analysis(db, asset: Asset, product_name: str, work: Path) -> None:
    if asset.analysis:
        return
    path = library.fetch_local(asset, work)
    result = analyze_video(path, asset.duration or 0.0, product_name)
    asset.analysis = result.model_dump(exclude={"cenas"})
    asset.scenes = scenes_for_asset(result)


# As chamadas à IA podem demorar; por isso nenhuma sessão do banco fica aberta durante elas.

def run_generation(job_id: str) -> None:
    rep = JobReporter(job_id)
    work = get_settings().work_dir / job_id
    try:
        rep.start()
        with session_scope() as db:
            job = db.get(Job, job_id)
            params = dict(job.params or {})
            project = db.get(Project, job.project_id)
            product = db.get(Product, project.product_id)
            _ = product.offers
            settings = dict(project.settings or {})
            offer = effective_offer(product, settings)
            ids = settings.get("asset_ids")
            q = select(Asset).where(Asset.kind == "video",
                                    Asset.authorization_status == AuthorizationStatus.AUTHORIZED)
            q = q.where(Asset.id.in_(ids)) if ids else q.where(Asset.product_id == product.id)
            assets = list(db.scalars(q.order_by(Asset.created_at)))
            project_id = project.id
        layouts = params.get("layouts") or None
        n = len(layouts) if layouts else max(1, min(int(params.get("count", 3)), 10))
        mode = params.get("mode") or settings.get("copy_mode", "white")
        if not assets:
            raise RuntimeError("nenhum vídeo autorizado para este produto")

        rep.progress("analisando o produto", 0.05)
        if not product.analysis:
            analysis = analyze_product(product, offer).model_dump()
            with session_scope() as db:
                db.get(Product, product.id).analysis = analysis
            product.analysis = analysis

        for k, a in enumerate(assets):
            if rep.should_cancel():
                raise Cancelled()
            if a.analysis:
                continue
            rep.progress(f"analisando vídeo {k + 1}/{len(assets)}", 0.1 + 0.4 * k / len(assets))
            result = analyze_video(library.fetch_local(a, work), a.duration or 0.0, product.name)
            a.analysis, a.scenes = result.model_dump(exclude={"cenas"}), scenes_for_asset(result)
            with session_scope() as db:
                row = db.get(Asset, a.id)
                row.analysis, row.scenes = a.analysis, a.scenes

        if rep.should_cancel():
            raise Cancelled()
        videos = [VideoContext(f"V{k + 1}", a) for k, a in enumerate(assets)]
        rep.progress(f"criando {n} estratégias e roteiros", 0.55)
        results = generate_variations(product, offer, product.analysis, videos, n, mode,
                                      preferences=settings.get("preferences", []), layouts=layouts)
        # vozes do lote: alterna ou sorteia entre as vozes escolhidas no projeto
        from .voices import assign_voices

        voice_ids = settings.get("voice_ids") or ([settings["voice_id"]] if settings.get("voice_id") else [])
        voices = assign_voices(voice_ids, len(results), settings.get("voice_strategy", "alternar"))
        created = []
        with session_scope() as db:
            project = db.get(Project, project_id)
            slot = max((c.slot for c in project.creatives), default=0)
            for k, (st, script, issues, layout) in enumerate(results):
                slot += 1
                c = Creative(project_id=project_id, slot=slot, version=1, angle=st.angulo,
                             script=script.model_dump(mode="json"),
                             settings={"mode": mode, "strategy": st.model_dump(), "layout": layout,
                                       **({"voice_id": voices[k]} if voices else {}),
                                       "warnings": [i.as_dict() for i in issues]})
                db.add(c)
                db.flush()
                created.append(c.id)
            db.get(Job, job_id).result = {"creative_ids": created}
        if params.get("produce", True):
            from .pipeline import enqueue

            jobs = [enqueue(cid) for cid in created]
            with session_scope() as db:
                db.get(Job, job_id).result = {"creative_ids": created, "produce_job_ids": jobs}
        rep.succeed()
    except Cancelled:
        rep.cancelled()
    except Exception as e:
        rep.fail(f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def enqueue_generation(project_id: str, params: dict) -> str:
    with session_scope() as db:
        job = Job(project_id=project_id, kind="generate", params=params, status=JobStatus.QUEUED)
        db.add(job)
        db.flush()
        job_id = job.id
    if get_settings().eager_jobs:
        run_generation(job_id)
    else:
        from .worker import generate_task

        res = generate_task.delay(job_id)
        with session_scope() as db:
            db.get(Job, job_id).worker_task_id = res.id
    return job_id
