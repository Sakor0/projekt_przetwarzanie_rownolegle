"""
Engine REST API — receives scraping jobs from the interface container,
runs them in worker processes, and exposes job/result endpoints.

Endpoints
─────────
POST /jobs              submit a new scraping job (runs asynchronously)
GET  /jobs              list all jobs
GET  /jobs/<job_id>     get job status
GET  /jobs/<job_id>/results   get scraped results for a job
GET  /health            liveness probe
"""

import logging
import multiprocessing
import os
import threading
import uuid
from flask import Flask, jsonify, request

import db
import scraper_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(processName)s] %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# Required for ProcessPoolExecutor on Windows / some Linux configs
multiprocessing.set_start_method("spawn", force=True)


# ── helpers ───────────────────────────────────────────────────────────────────

def _run_job_background(job_id: str, urls: list[str], worker_count: int):
    """Runs submit_job in a daemon thread so the HTTP response returns fast."""
    try:
        scraper_engine.submit_job(job_id, urls, worker_count)
        logger.info("Job %s completed", job_id)
    except Exception:
        logger.exception("Job %s failed", job_id)


# ── routes ────────────────────────────────────────────────────────────────────

@app.route("/health")
def health():
    return jsonify({"status": "ok", "workers_available": multiprocessing.cpu_count()})


@app.route("/jobs", methods=["POST"])
def create_job():
    body = request.get_json(force=True, silent=True) or {}

    name = body.get("name", "untitled")
    urls = body.get("urls", [])
    worker_count = body.get("worker_count")  # None → auto (cpu_count)

    if not urls or not isinstance(urls, list):
        return jsonify({"error": "urls must be a non-empty list"}), 400

    urls = [u.strip() for u in urls if isinstance(u, str) and u.strip()]
    if not urls:
        return jsonify({"error": "no valid URLs provided"}), 400

    cpu_cores = multiprocessing.cpu_count()
    if worker_count is None:
        worker_count = min(cpu_cores, len(urls))
    else:
        worker_count = max(1, min(int(worker_count), cpu_cores))

    job_id = str(uuid.uuid4())
    job = db.create_job(job_id, name, urls, worker_count)

    thread = threading.Thread(
        target=_run_job_background,
        args=(job_id, urls, worker_count),
        daemon=True,
    )
    thread.start()

    return jsonify(job), 202


@app.route("/jobs", methods=["GET"])
def list_jobs():
    return jsonify(db.list_jobs())


@app.route("/jobs/<job_id>", methods=["GET"])
def get_job(job_id: str):
    job = db.get_job(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    return jsonify(job)


@app.route("/jobs/<job_id>/results", methods=["GET"])
def get_results(job_id: str):
    job = db.get_job(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    results = db.get_results(job_id)
    summary = db.get_results_summary(job_id)
    return jsonify({"job": job, "summary": summary, "results": results})


# ── startup ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    db.ensure_indexes()
    port = int(os.environ.get("ENGINE_PORT", 5001))
    app.run(host="0.0.0.0", port=port, debug=False)
