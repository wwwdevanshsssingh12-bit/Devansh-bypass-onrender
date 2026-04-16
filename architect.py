import os
import asyncio
import logging
import time
from contextlib import asynccontextmanager
from collections import deque

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import routing

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("architect")

START_TIME = time.time()
bypass_count = 0
job_queue: deque = deque(maxlen=500)
_queue_lock = asyncio.Lock()


class BypassRequest(BaseModel):
    url: str
    job_id: str | None = None


class BypassResult(BaseModel):
    success: bool
    result: str | None
    link_type: str
    api_used: str | None
    error: str | None = None
    elapsed: float
    job_id: str | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Bypass Hub starting up")
    yield
    logger.info("Bypass Hub shutting down")


app = FastAPI(
    title="Bypass Hub",
    description="FastAPI architect hub for the Discord bypass bot",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/")
async def root():
    return {"status": "ok", "service": "Bypass Hub", "uptime": round(time.time() - START_TIME, 2)}


@app.get("/health")
async def health():
    return JSONResponse(
        content={
            "status": "healthy",
            "uptime_seconds": round(time.time() - START_TIME, 2),
            "bypasses_total": bypass_count,
            "queue_depth": len(job_queue),
        }
    )


@app.get("/stats")
async def stats():
    return {
        "uptime_seconds": round(time.time() - START_TIME, 2),
        "bypasses_total": bypass_count,
        "queue_depth": len(job_queue),
        "supported_domains": len(routing.get_all_supported_domains()),
    }


@app.get("/domains")
async def list_domains():
    return {"domains": routing.get_all_supported_domains()}


@app.post("/bypass", response_model=BypassResult)
async def bypass_url(req: BypassRequest):
    global bypass_count

    url = req.url.strip()
    if not url.startswith("http"):
        raise HTTPException(status_code=400, detail="URL must start with http or https")

    start = time.perf_counter()
    try:
        res = await routing.route(url)
    except Exception as exc:
        logger.exception("Unhandled error during bypass: %s", exc)
        raise HTTPException(status_code=500, detail="Internal bypass error") from exc

    elapsed = round(time.perf_counter() - start, 3)

    if res["success"]:
        bypass_count += 1

    record = {
        "job_id": req.job_id,
        "url": url,
        "success": res["success"],
        "elapsed": elapsed,
        "timestamp": time.time(),
    }
    async with _queue_lock:
        job_queue.append(record)

    return BypassResult(
        success=res["success"],
        result=res.get("result"),
        link_type=res["link_type"],
        api_used=res.get("api_used"),
        error=res.get("error"),
        elapsed=elapsed,
        job_id=req.job_id,
    )


@app.get("/jobs/recent")
async def recent_jobs(limit: int = 20):
    jobs = list(job_queue)[-limit:]
    return {"jobs": list(reversed(jobs))}


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled exception: %s", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(
        "architect:app",
        host="0.0.0.0",
        port=port,
        log_level="info",
        workers=1,
        loop="asyncio",
    )
