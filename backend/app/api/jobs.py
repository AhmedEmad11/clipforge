from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from rq.exceptions import NoSuchJobError
from rq.job import Job

from app.queue import get_queue, get_redis
from app.workers.jobs import ping

router = APIRouter(prefix="/jobs")


class PingRequest(BaseModel):
    payload: str = "ping"


class JobCreated(BaseModel):
    job_id: str


class JobStatus(BaseModel):
    job_id: str
    status: str
    result: dict[str, Any] | None = None
    error: str | None = None


@router.post("/ping", response_model=JobCreated, status_code=202)
def enqueue_ping(body: PingRequest | None = None) -> JobCreated:
    payload = body.payload if body else "ping"
    job = get_queue().enqueue(ping, payload, result_ttl=3600)
    return JobCreated(job_id=job.id)


@router.get("/{job_id}", response_model=JobStatus)
def job_status(job_id: str) -> JobStatus:
    try:
        job = Job.fetch(job_id, connection=get_redis())
    except NoSuchJobError:
        raise HTTPException(
            status_code=404, detail="Job not found. It may have expired; reload the page."
        ) from None
    result = job.result if isinstance(job.result, dict) else None
    error = None
    if job.is_failed:
        latest = job.latest_result()
        trace = (latest.exc_string if latest else None) or "failed"
        error = trace.strip().splitlines()[-1]
    return JobStatus(job_id=job.id, status=job.get_status(), result=result, error=error)
