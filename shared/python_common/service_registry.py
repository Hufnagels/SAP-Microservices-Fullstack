"""
Service self-registration with auth-service.

Készítő: CLAUDE | Model: Opus 5.5 | Készült: 2026-12-09 | Verzió: 0.1.0
Módosítás dátuma: 2026-12-09 | Módosítás leírása: első változat

Each service calls register_service(...) once at import/startup. A daemon thread
POSTs the service's own description to auth-service (/auth/services/register),
retrying with backoff until it succeeds or gives up. Startup is never blocked and
nothing is raised: a missing registration only means the admin list is stale.

Environment:
  SERVICE_REGISTRATION_TOKEN  shared secret; if empty, registration is skipped
  AUTH_SERVICE_URL            default http://auth-service:8000

Only the standard library is used, so any service can import it.

Verziótörténet:
  0.1.0  2026-12-09  első változat
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("service_registry")

_DEFAULT_AUTH_URL = "http://auth-service:8000"
_MAX_WAIT_S = 600          # give up after ~10 minutes
_started: set[str] = set()  # avoid double threads on re-import
_lock = threading.Lock()


def build_payload(*, name: str, api_endpoint: str, pascal_name: str | None = None,
                  description: str | None = None, port: int = 8000,
                  service_url: str | None = None, make_command: str | None = None) -> dict:
    if not name or not api_endpoint.startswith("/"):
        raise ValueError("name is required and api_endpoint must start with '/'")
    return {
        "name": name,
        "pascal_name": pascal_name or "".join(p.capitalize() for p in name.split("-")),
        "description": description,
        "service_url": service_url or f"http://{name}:{port}",
        "port": port,
        "make_command": make_command,
        "api_endpoint": api_endpoint,
    }


def _post(url: str, token: str, payload: dict, timeout: float = 5.0) -> int:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "X-Registration-Token": token},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status


def _run(url: str, token: str, payload: dict) -> None:
    delay, waited = 2.0, 0.0
    while True:
        try:
            status = _post(url, token, payload)
            log.info("registered %s at %s (HTTP %s)", payload["name"], url, status)
            return
        except urllib.error.HTTPError as e:
            # 401/403/422: retrying will not help
            if e.code in (400, 401, 403, 422):
                log.error("registration of %s rejected: HTTP %s", payload["name"], e.code)
                return
            log.warning("registration of %s failed: HTTP %s, retry in %.0fs", payload["name"], e.code, delay)
        except Exception as e:  # auth-service not up yet, DNS, timeout
            log.warning("registration of %s failed: %s, retry in %.0fs", payload["name"], e, delay)
        if waited >= _MAX_WAIT_S:
            log.error("registration of %s gave up after %.0fs", payload["name"], waited)
            return
        time.sleep(delay)
        waited += delay
        delay = min(delay * 2, 60.0)


def register_service(**kwargs) -> bool:
    """Start background registration. Returns True if a thread was started."""
    token = os.getenv("SERVICE_REGISTRATION_TOKEN", "").strip()
    if not token:
        log.info("SERVICE_REGISTRATION_TOKEN not set; skipping self-registration")
        return False
    payload = build_payload(**kwargs)
    with _lock:
        if payload["name"] in _started:
            return False
        _started.add(payload["name"])
    url = os.getenv("AUTH_SERVICE_URL", _DEFAULT_AUTH_URL).rstrip("/") + "/auth/services/register"
    threading.Thread(target=_run, args=(url, token, payload), daemon=True,
                     name=f"register-{payload['name']}").start()
    return True
