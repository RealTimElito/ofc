"""Fixed five-editor diagnostic, identical on reference and candidate images."""

import concurrent.futures
import http.cookiejar
import json
import math
import threading
import time
import urllib.request


def summarize(samples):
    values = sorted(samples)
    return {
        "count": len(values),
        **{
            f"p{p}_ms": round(values[math.ceil(len(values) * p / 100) - 1], 3) for p in (50, 95, 99)
        },
    }


def measure_editors(compose, origin, context):
    compose(
        "exec",
        "-T",
        "api",
        "python",
        "-c",
        """from sqlalchemy.orm import Session
from app.db.session import get_engine
from app.models import User, Membership
from app.auth import hasher
with Session(get_engine()) as db:
 password = hasher.hash('synthetic-editor-password')
 for i in range(5):
  db.add(User(id=10+i,username='editor'+str(i),password_hash=password,admin=False))
 db.flush()
 for i in range(5): db.add(Membership(user_id=10+i,project_id=2,role='author'))
 db.commit()
""",
    )
    barrier = threading.Barrier(5)

    def editor(index):
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(jar),
            urllib.request.HTTPSHandler(context=context),
        )

        def request(path, body=None, method=None):
            headers = {"Origin": origin, "Content-Type": "application/json"}
            csrf = next((x.value for x in jar if x.name == "ofc_csrf"), None)
            if csrf:
                headers["X-CSRF-Token"] = csrf
            req = urllib.request.Request(
                origin + "/api" + path,
                data=json.dumps(body).encode() if body is not None else None,
                headers=headers,
                method=method,
            )
            start = time.perf_counter()
            with opener.open(req, timeout=30) as response:
                data = json.loads(response.read())
                timing = response.headers.get("Server-Timing", "")
            elapsed = (time.perf_counter() - start) * 1000
            trace = {
                p.split(";dur=")[0].strip(): float(p.split(";dur=")[1])
                for p in timing.split(",")
                if ";dur=" in p
            }
            return data, {"milliseconds": elapsed, "trace": trace}

        request(
            "/auth/login",
            {"username": "editor" + str(index), "password": "synthetic-editor-password"},
        )
        request("/auth/project/2", {}, "POST")
        report, _ = request("/reports", {"title": f"Editor {index}", "use_all_examples": False})
        body = (
            "SYNTHETIC widgets report text. " * 300
            + "\n\n| Metric | Value |\n|---|---|\n| Widgets | 42 |"
        )
        samples = {name: [] for name in ("list", "open", "save")}

        def cycle(measured):
            nonlocal report
            _, listing = request("/reports")
            report, opening = request(f"/reports/{report['id']}")
            report, saving = request(
                f"/reports/{report['id']}", {"version": report["version"], "body_md": body}, "PATCH"
            )
            if measured:
                for name, sample in zip(samples, (listing, opening, saving), strict=True):
                    samples[name].append(sample)

        barrier.wait(timeout=60)
        for _ in range(2):
            cycle(False)
        barrier.wait(timeout=60)
        for _ in range(20):
            cycle(True)
        return samples

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        editors = list(pool.map(editor, range(5)))
    result = {
        "concurrency": 5,
        "sessions": 5,
        "generation_active": False,
        "warmup_cycles_per_editor": 2,
        "measured_cycles_per_editor": 20,
        "endpoints": {
            "list": "GET /api/reports",
            "open": "GET /api/reports/{id}",
            "save": "PATCH /api/reports/{id}",
        },
        "reports": 7,
        "editor_report_words": 1200,
        "gate": "Diagnostic only; two real generation jobs still required",
    }
    for name in ("list", "open", "save"):
        samples = [s for editor in editors for s in editor[name]]
        result[name] = {
            **summarize([s["milliseconds"] for s in samples]),
            "errors": 0,
            "samples": samples,
        }
        spans = {key for sample in samples for key in sample["trace"]}
        result[name]["trace"] = {
            key: summarize([s["trace"].get(key, 0) for s in samples]) for key in sorted(spans)
        }
    return result
