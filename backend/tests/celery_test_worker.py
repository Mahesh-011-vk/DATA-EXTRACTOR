from __future__ import annotations

import os

from app.workers.celery_app import celery_app

_RETRY_ATTEMPTS: dict[str, int] = {}


@celery_app.task(bind=True, name="tests.celery_test_worker.retry_then_succeed", max_retries=2)
def retry_then_succeed(self, token: str) -> str:
    count = _RETRY_ATTEMPTS.get(token, 0) + 1
    _RETRY_ATTEMPTS[token] = count
    if count == 1:
        raise self.retry(exc=RuntimeError("transient error"), countdown=0)
    return f"ok_after_{count}_attempts"


@celery_app.task(name="tests.celery_test_worker.always_fail")
def always_fail() -> None:
    raise ValueError("intentional terminal failure")
