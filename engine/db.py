"""
MongoDB data-access layer for the scraping engine.
Each function creates its own client so it is safe to call from worker processes.
"""

import os
from datetime import datetime, timezone
from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.collection import Collection

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://mongo:27017/scraper")


def _get_db():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    db_name = MONGO_URI.rsplit("/", 1)[-1].split("?")[0] or "scraper"
    return client[db_name]


# ── Jobs ──────────────────────────────────────────────────────────────────────

def create_job(job_id: str, name: str, urls: list[str], worker_count: int) -> dict:
    db = _get_db()
    doc = {
        "job_id": job_id,
        "name": name,
        "urls": urls,
        "status": "pending",
        "created_at": datetime.now(timezone.utc),
        "started_at": None,
        "completed_at": None,
        "worker_count": worker_count,
        "progress": {"total": len(urls), "processed": 0},
        "error": None,
    }
    db.jobs.insert_one(doc)
    doc.pop("_id", None)
    return doc


def get_job(job_id: str) -> dict | None:
    db = _get_db()
    doc = db.jobs.find_one({"job_id": job_id}, {"_id": 0})
    return doc


def list_jobs(limit: int = 50) -> list[dict]:
    db = _get_db()
    return list(
        db.jobs.find({}, {"_id": 0}).sort("created_at", DESCENDING).limit(limit)
    )


def update_job_status(job_id: str, status: str, **extra):
    db = _get_db()
    update: dict = {"status": status}
    if status == "running":
        update["started_at"] = datetime.now(timezone.utc)
    elif status in ("completed", "failed"):
        update["completed_at"] = datetime.now(timezone.utc)
    update.update(extra)
    db.jobs.update_one({"job_id": job_id}, {"$set": update})


def increment_progress(job_id: str):
    db = _get_db()
    db.jobs.update_one(
        {"job_id": job_id}, {"$inc": {"progress.processed": 1}}
    )


# ── Scraped results ───────────────────────────────────────────────────────────

def save_result(job_id: str, data: dict):
    """data is the dict returned by parser.parse_page()."""
    db = _get_db()
    doc = {
        "job_id": job_id,
        "scraped_at": datetime.now(timezone.utc),
        **data,
    }
    db.results.insert_one(doc)


def get_results(job_id: str) -> list[dict]:
    db = _get_db()
    return list(
        db.results.find({"job_id": job_id}, {"_id": 0}).sort("scraped_at", ASCENDING)
    )


def get_results_summary(job_id: str) -> dict:
    """Aggregate counts across all results for a job."""
    db = _get_db()
    pipeline = [
        {"$match": {"job_id": job_id}},
        {
            "$group": {
                "_id": None,
                "pages": {"$sum": 1},
                "emails": {"$sum": {"$size": {"$ifNull": ["$emails", []]}}},
                "phones": {"$sum": {"$size": {"$ifNull": ["$phones", []]}}},
                "addresses": {"$sum": {"$size": {"$ifNull": ["$addresses", []]}}},
            }
        },
    ]
    rows = list(db.results.aggregate(pipeline))
    if not rows:
        return {"pages": 0, "emails": 0, "phones": 0, "addresses": 0}
    row = rows[0]
    row.pop("_id", None)
    return row


def ensure_indexes():
    db = _get_db()
    db.jobs.create_index([("job_id", ASCENDING)], unique=True)
    db.jobs.create_index([("created_at", DESCENDING)])
    db.results.create_index([("job_id", ASCENDING)])
    db.results.create_index([("url", ASCENDING)])
