import os
import sqlite3
import json
import io
import csv
from datetime import datetime
from typing import Optional

# Render persistent disk: set DB_PATH=/data/scraper.db in env vars
DB_PATH = os.environ.get("DB_PATH", "scraper.db")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS scrape_jobs (
            id          TEXT PRIMARY KEY,
            url         TEXT NOT NULL,
            status      TEXT DEFAULT 'pending',
            pages_done  INTEGER DEFAULT 0,
            rows_found  INTEGER DEFAULT 0,
            total_pages INTEGER DEFAULT 0,
            error_msg   TEXT,
            created_at  TEXT NOT NULL,
            completed_at TEXT
        );

        CREATE TABLE IF NOT EXISTS scrape_rows (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id      TEXT NOT NULL,
            page_num    INTEGER NOT NULL,
            row_index   INTEGER NOT NULL,
            data        TEXT NOT NULL,
            FOREIGN KEY (job_id) REFERENCES scrape_jobs(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_rows_job ON scrape_rows(job_id);
        CREATE INDEX IF NOT EXISTS idx_jobs_created ON scrape_jobs(created_at);
    """)
    conn.commit()
    conn.close()


def create_job(job_id: str, url: str):
    conn = get_conn()
    conn.execute(
        "INSERT INTO scrape_jobs (id, url, created_at) VALUES (?, ?, ?)",
        (job_id, url, datetime.utcnow().isoformat()),
    )
    conn.commit()
    conn.close()


def update_status(job_id: str, status: str, error: str = None):
    conn = get_conn()
    completed_at = datetime.utcnow().isoformat() if status in ("completed", "failed") else None
    conn.execute(
        "UPDATE scrape_jobs SET status=?, error_msg=?, completed_at=? WHERE id=?",
        (status, error, completed_at, job_id),
    )
    conn.commit()
    conn.close()


def update_progress(job_id: str, pages_done: int, rows_found: int):
    conn = get_conn()
    conn.execute(
        "UPDATE scrape_jobs SET pages_done=?, rows_found=? WHERE id=?",
        (pages_done, rows_found, job_id),
    )
    conn.commit()
    conn.close()


def save_rows(job_id: str, rows: list[dict]):
    if not rows:
        return
    conn = get_conn()
    conn.executemany(
        "INSERT INTO scrape_rows (job_id, page_num, row_index, data) VALUES (?,?,?,?)",
        [(job_id, r["page_num"], r["row_index"], json.dumps(r["data"])) for r in rows],
    )
    conn.execute(
        "UPDATE scrape_jobs SET rows_found=?, pages_done=(SELECT MAX(page_num) FROM scrape_rows WHERE job_id=?) WHERE id=?",
        (len(rows), job_id, job_id),
    )
    conn.commit()
    conn.close()


def get_jobs(start_date: Optional[str] = None, end_date: Optional[str] = None):
    conn = get_conn()
    clauses, params = [], []
    if start_date:
        clauses.append("created_at >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("created_at <= ?")
        params.append(end_date + "T23:59:59")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM scrape_jobs {where} ORDER BY created_at DESC LIMIT 200",
        params,
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_job(job_id: str):
    conn = get_conn()
    row = conn.execute("SELECT * FROM scrape_jobs WHERE id=?", (job_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_results(job_id: str):
    conn = get_conn()
    rows = conn.execute(
        "SELECT page_num, row_index, data FROM scrape_rows WHERE job_id=? ORDER BY page_num, row_index",
        (job_id,),
    ).fetchall()
    conn.close()
    return [{"page_num": r["page_num"], "row_index": r["row_index"], "data": json.loads(r["data"])} for r in rows]


def build_csv(job_id: str) -> tuple[str, str]:
    """Returns (csv_content, filename)."""
    job = get_job(job_id)
    rows = get_results(job_id)
    if not rows:
        return "", "empty.csv"

    all_keys: list[str] = []
    seen = set()
    for r in rows:
        for k in r["data"].keys():
            if k not in seen:
                all_keys.append(k)
                seen.add(k)

    out = io.StringIO()
    fieldnames = ["_page", "_row"] + all_keys
    writer = csv.DictWriter(out, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({"_page": r["page_num"], "_row": r["row_index"], **r["data"]})

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    filename = f"scrape_{job_id[:8]}_{ts}.csv"
    return out.getvalue(), filename


def delete_job(job_id: str):
    conn = get_conn()
    conn.execute("DELETE FROM scrape_rows WHERE job_id=?", (job_id,))
    conn.execute("DELETE FROM scrape_jobs WHERE id=?", (job_id,))
    conn.commit()
    conn.close()
