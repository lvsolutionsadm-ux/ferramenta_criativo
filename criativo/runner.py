"""Execução das tarefas em segundo plano.

Modos (CRIATIVO_JOB_RUNNER):
- "thread" (padrão): as tarefas rodam em threads do próprio servidor. Não precisa de Redis,
  funciona no Windows e o progresso aparece na interface em tempo real.
- "celery": fila Celery/Redis com workers separados (para vários computadores ou muitos vídeos).
- "eager": executa na hora, dentro da requisição (testes). CRIATIVO_EAGER_JOBS=1 também liga este modo.
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from .config import get_settings

_executor: ThreadPoolExecutor | None = None
_lock = threading.Lock()


def mode() -> str:
    if get_settings().eager_jobs:
        return "eager"
    return os.environ.get("CRIATIVO_JOB_RUNNER", "thread")


def _functions() -> dict[str, Callable[[str], None]]:
    from .ad_review import run_ad_analysis
    from .generation import run_generation
    from .pipeline import produce
    from .studio import run_studio

    return {"produce": produce, "generate": run_generation, "studio": run_studio, "analysis": run_ad_analysis}


def _pool() -> ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            workers = max(1, int(os.environ.get("CRIATIVO_JOB_WORKERS", "2")))
            _executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="tarefa")
        return _executor


def submit(kind: str, job_id: str) -> None:
    from .db import session_scope
    from .models import Job

    m = mode()
    fn = _functions()[kind]
    if m == "eager":
        fn(job_id)
    elif m == "celery":
        from . import worker

        task = {"produce": worker.produce_task, "generate": worker.generate_task,
                "studio": worker.studio_task, "analysis": worker.analysis_task}[kind]
        res = task.delay(job_id)
        with session_scope() as db:
            db.get(Job, job_id).worker_task_id = res.id
    else:
        _pool().submit(_safe, fn, job_id)


def _safe(fn, job_id: str) -> None:
    try:
        fn(job_id)
    except Exception as e:  # as funções já registram o erro; isto é só a última proteção
        from .jobs import JobReporter

        JobReporter(job_id).fail(f"{type(e).__name__}: {e}")


def recover_interrupted() -> int:
    """No modo thread, tarefas que estavam rodando quando o servidor parou nunca vão terminar:
    marca como interrompidas para a interface não ficar esperando para sempre."""
    if mode() != "thread":
        return 0
    from sqlalchemy import select

    from .db import session_scope
    from .models import Job, JobStatus

    n = 0
    with session_scope() as db:
        for job in db.scalars(select(Job).where(Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))):
            job.status = JobStatus.FAILED
            job.error = "a tarefa foi interrompida porque o servidor foi reiniciado; gere de novo"
            job.finished_at = datetime.now(timezone.utc)
            n += 1
    return n
