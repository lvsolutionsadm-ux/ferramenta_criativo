"""Acompanhamento de tarefas: progresso, cancelamento e erros."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from .db import session_scope
from .models import Job, JobStatus

TERMINAL = {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}


class JobReporter:
    """Atualiza o progresso de um job em sessões curtas, para a interface ver em tempo real."""

    def __init__(self, job_id: str):
        self.job_id = job_id
        self._last_cancel_check = 0.0
        self._cancelled = False

    def _update(self, **fields) -> None:
        with session_scope() as db:
            job = db.get(Job, self.job_id)
            for k, v in fields.items():
                setattr(job, k, v)

    def start(self) -> None:
        self._update(status=JobStatus.RUNNING, started_at=datetime.now(timezone.utc), step="iniciando", progress=0.0)

    def progress(self, step: str, fraction: float, stage: int | None = None) -> None:
        fields = {"step": step, "progress": round(min(max(fraction, 0.0), 1.0), 3)}
        if stage is not None:
            fields["stage"] = stage
        self._update(**fields)

    def succeed(self) -> None:
        self._update(status=JobStatus.SUCCEEDED, progress=1.0, step="concluído", finished_at=datetime.now(timezone.utc))

    def fail(self, message: str) -> None:
        self._update(status=JobStatus.FAILED, error=message[:4000], finished_at=datetime.now(timezone.utc))

    def cancelled(self) -> None:
        self._update(status=JobStatus.CANCELLED, step="cancelado", finished_at=datetime.now(timezone.utc))

    def should_cancel(self) -> bool:
        if self._cancelled:
            return True
        now = time.monotonic()
        if now - self._last_cancel_check < 1.0:
            return False
        self._last_cancel_check = now
        with session_scope() as db:
            self._cancelled = bool(db.get(Job, self.job_id).cancel_requested)
        return self._cancelled


def request_cancel(job_id: str) -> Job:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            raise KeyError(job_id)
        if job.status in TERMINAL:
            return job
        job.cancel_requested = True
        if job.status == JobStatus.QUEUED:
            job.status = JobStatus.CANCELLED
            job.step = "cancelado antes de começar"
            job.finished_at = datetime.now(timezone.utc)
        task_id = job.worker_task_id
    if task_id:
        try:
            from .worker import celery_app

            celery_app.control.revoke(task_id)
        except Exception:
            pass  # o worker também verifica o pedido de cancelamento durante a execução
    with session_scope() as db:
        return db.get(Job, job_id)
