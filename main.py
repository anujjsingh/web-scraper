"""
FastAPI web scraper backend.
Run: uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""

import asyncio
import uuid
from pathlib import Path
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import database as db
import scraper as sc

app = FastAPI(title="WebScraper")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")

db.init_db()


# ── Models ────────────────────────────────────────────────────────────────────

class ScrapeRequest(BaseModel):
    url: str
    max_pages: int = 20
    wait_ms: int = 2000


# ── Background task ───────────────────────────────────────────────────────────

async def _run_scrape(job_id: str, url: str, max_pages: int, wait_ms: int):
    db.update_status(job_id, "running")
    try:
        rows = await sc.scrape(
            url,
            max_pages=max_pages,
            wait_ms=wait_ms,
            progress_cb=lambda pages, total: db.update_progress(job_id, pages, total),
        )
        db.save_rows(job_id, rows)
        db.update_status(job_id, "completed")
    except Exception as exc:
        db.update_status(job_id, "failed", str(exc))


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
async def root():
    return FileResponse(STATIC / "index.html")


@app.post("/api/scrape")
async def start_scrape(req: ScrapeRequest, background_tasks: BackgroundTasks):
    if not req.url.startswith(("http://", "https://")):
        raise HTTPException(400, "URL must start with http:// or https://")
    job_id = str(uuid.uuid4())
    db.create_job(job_id, req.url)
    background_tasks.add_task(_run_scrape, job_id, req.url, req.max_pages, req.wait_ms)
    return {"job_id": job_id}


@app.get("/api/jobs")
async def list_jobs(start_date: Optional[str] = None, end_date: Optional[str] = None):
    return db.get_jobs(start_date, end_date)


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/api/jobs/{job_id}/results")
async def get_results(job_id: str):
    if not db.get_job(job_id):
        raise HTTPException(404, "Job not found")
    return db.get_results(job_id)


@app.get("/api/jobs/{job_id}/csv")
async def download_csv(job_id: str):
    if not db.get_job(job_id):
        raise HTTPException(404, "Job not found")
    csv_content, filename = db.build_csv(job_id)
    if not csv_content:
        raise HTTPException(404, "No results to export")
    return StreamingResponse(
        iter([csv_content]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str):
    if not db.get_job(job_id):
        raise HTTPException(404, "Job not found")
    db.delete_job(job_id)
    return {"status": "deleted"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
