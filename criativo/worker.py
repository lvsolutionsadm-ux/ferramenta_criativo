"""Workers Celery. Rode vários para produzir vídeos em paralelo:

    celery -A criativo.worker worker --concurrency=2 --loglevel=info
"""
from __future__ import annotations

from celery import Celery

from .config import get_settings
from .db import init_db

_s = get_settings()
celery_app = Celery("criativo", broker=_s.redis_url, backend=_s.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,   # cada worker pega um vídeo por vez
    task_track_started=True,
)


@celery_app.task(name="criativo.produce")
def produce_task(job_id: str) -> str:
    from .pipeline import produce

    init_db()
    produce(job_id)
    return job_id


@celery_app.task(name="criativo.generate")
def generate_task(job_id: str) -> str:
    from .generation import run_generation

    init_db()
    run_generation(job_id)
    return job_id


@celery_app.task(name="criativo.studio")
def studio_task(job_id: str) -> str:
    from .studio import run_studio

    init_db()
    run_studio(job_id)
    return job_id


@celery_app.task(name="criativo.analysis")
def analysis_task(job_id: str) -> str:
    from .ad_review import run_ad_analysis

    init_db()
    run_ad_analysis(job_id)
    return job_id
