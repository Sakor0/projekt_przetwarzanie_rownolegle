"""
Distributed scraping engine — multiprocessing + asyncio.

Topology
────────
  submit_job()
      │
      ├─ splits URL list into N chunks  (N = worker_count ≤ cpu_count)
      │
      └─ ProcessPoolExecutor
             │
             ├─ Worker process 0  →  asyncio.run(scrape_chunk([url0, url3, …]))
             ├─ Worker process 1  →  asyncio.run(scrape_chunk([url1, url4, …]))
             └─ Worker process 2  →  asyncio.run(scrape_chunk([url2, url5, …]))

Each worker process owns its own asyncio event-loop and fetches all its
assigned URLs concurrently via aiohttp.  Results are written to MongoDB
directly from the worker (each process opens its own MongoClient).
"""

import asyncio
import logging
import math
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Optional

import aiohttp

import db
import parser as page_parser

logger = logging.getLogger(__name__)

# ── tunables ──────────────────────────────────────────────────────────────────

FETCH_TIMEOUT   = int(os.environ.get("FETCH_TIMEOUT",   "15"))   # seconds
MAX_CONCURRENCY = int(os.environ.get("MAX_CONCURRENCY", "20"))    # per process
USER_AGENT      = (
    "Mozilla/5.0 (compatible; DistributedScraper/1.0; "
    "+https://github.com/example/scraper)"
)


# ── worker (runs inside a separate OS process) ────────────────────────────────

def _worker_process(urls: list[str], job_id: str, mongo_uri: str):
    """
    Entry point for each worker process.
    Sets up its own asyncio loop and MongoDB connection string via env.
    """
    os.environ["MONGO_URI"] = mongo_uri
    try:
        asyncio.run(_async_scrape_chunk(urls, job_id))
    except Exception as exc:
        logger.error("Worker process crashed: %s", exc, exc_info=True)


async def _async_scrape_chunk(urls: list[str], job_id: str):
    """Fetch + parse URLs concurrently inside one process."""
    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)
    timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT)
    headers = {"User-Agent": USER_AGENT}

    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        tasks = [
            _fetch_and_store(session, url, job_id, semaphore)
            for url in urls
        ]
        await asyncio.gather(*tasks, return_exceptions=True)


async def _fetch_and_store(
    session: aiohttp.ClientSession,
    url: str,
    job_id: str,
    semaphore: asyncio.Semaphore,
):
    async with semaphore:
        try:
            async with session.get(url, allow_redirects=True) as resp:
                content_type = resp.headers.get("Content-Type", "")
                if "html" not in content_type:
                    return
                html = await resp.text(errors="replace")

            data = page_parser.parse_page(html, url)
            db.save_result(job_id, data)

        except asyncio.TimeoutError:
            db.save_result(job_id, {"url": url, "error": "timeout"})
        except Exception as exc:
            db.save_result(job_id, {"url": url, "error": str(exc)})
        finally:
            db.increment_progress(job_id)


# ── orchestrator (runs in the engine's main process) ─────────────────────────

def _split(lst: list, n: int) -> list[list]:
    """Divide lst into n roughly equal chunks."""
    if not lst:
        return []
    size = math.ceil(len(lst) / n)
    return [lst[i : i + size] for i in range(0, len(lst), size)]


def submit_job(
    job_id: str,
    urls: list[str],
    worker_count: Optional[int] = None,
) -> int:
    """
    Distribute urls across worker_count processes and block until done.
    Returns the actual number of workers used.
    """
    cpu_cores = multiprocessing.cpu_count()
    worker_count = min(worker_count or cpu_cores, cpu_cores, len(urls))
    worker_count = max(1, worker_count)

    mongo_uri = os.environ.get("MONGO_URI", "mongodb://mongo:27017/scraper")
    chunks = _split(urls, worker_count)

    db.update_job_status(job_id, "running")

    try:
        with ProcessPoolExecutor(max_workers=worker_count) as pool:
            futures = [
                pool.submit(_worker_process, chunk, job_id, mongo_uri)
                for chunk in chunks
            ]
            for fut in as_completed(futures):
                exc = fut.exception()
                if exc:
                    logger.error("Worker future raised: %s", exc)

        db.update_job_status(job_id, "completed")
    except Exception as exc:
        db.update_job_status(job_id, "failed", error=str(exc))
        raise

    return worker_count
