"""
Flask web interface — talks to the engine over HTTP.
Provides a browser-based UI for submitting scraping jobs and viewing results.
"""

import os
from datetime import datetime, timezone

import requests
from flask import Flask, flash, redirect, render_template, request, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")

ENGINE_URL = os.environ.get("ENGINE_URL", "http://engine:5001")
REQUEST_TIMEOUT = 10  # seconds


# ── helpers ───────────────────────────────────────────────────────────────────

def _engine(method: str, path: str, **kwargs):
    url = ENGINE_URL.rstrip("/") + path
    try:
        resp = getattr(requests, method)(url, timeout=REQUEST_TIMEOUT, **kwargs)
        resp.raise_for_status()
        return resp.json(), None
    except requests.exceptions.ConnectionError:
        return None, "Cannot connect to engine. Is it running?"
    except requests.exceptions.HTTPError as exc:
        try:
            msg = exc.response.json().get("error", str(exc))
        except Exception:
            msg = str(exc)
        return None, msg
    except Exception as exc:
        return None, str(exc)


def _fmt_dt(value):
    if not value:
        return "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value.strftime("%Y-%m-%d %H:%M:%S UTC")


app.jinja_env.filters["fmt_dt"] = _fmt_dt


# ── routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    data, err = _engine("get", "/jobs")
    jobs = data or []
    return render_template("index.html", jobs=jobs, error=err)


@app.route("/jobs/new", methods=["GET", "POST"])
def new_job():
    if request.method == "GET":
        return render_template("new_job.html")

    name = request.form.get("name", "").strip() or "untitled"
    raw_urls = request.form.get("urls", "")
    worker_count_raw = request.form.get("worker_count", "").strip()

    urls = [u.strip() for u in raw_urls.splitlines() if u.strip()]
    if not urls:
        flash("Podaj co najmniej jeden URL.", "danger")
        return render_template("new_job.html", name=name, urls=raw_urls)

    payload = {"name": name, "urls": urls}
    if worker_count_raw.isdigit():
        payload["worker_count"] = int(worker_count_raw)

    data, err = _engine("post", "/jobs", json=payload)
    if err:
        flash(f"Błąd silnika: {err}", "danger")
        return render_template("new_job.html", name=name, urls=raw_urls)

    flash(f"Zadanie '{name}' zostało utworzone ({len(urls)} URL-i).", "success")
    return redirect(url_for("job_detail", job_id=data["job_id"]))


@app.route("/jobs/<job_id>")
def job_detail(job_id: str):
    data, err = _engine("get", f"/jobs/{job_id}")
    if err:
        flash(err, "danger")
        return redirect(url_for("index"))
    return render_template("job_detail.html", job=data)


@app.route("/jobs/<job_id>/results")
def job_results(job_id: str):
    data, err = _engine("get", f"/jobs/{job_id}/results")
    if err:
        flash(err, "danger")
        return redirect(url_for("job_detail", job_id=job_id))
    return render_template(
        "results.html",
        job=data["job"],
        summary=data["summary"],
        results=data["results"],
    )


@app.route("/health")
def health():
    from flask import jsonify
    engine_data, engine_err = _engine("get", "/health")
    return jsonify({
        "interface": "ok",
        "engine": engine_data or {"error": engine_err},
    })


if __name__ == "__main__":
    port = int(os.environ.get("INTERFACE_PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
