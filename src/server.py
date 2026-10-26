"""Local portal HTTP server supporting static UI hosting and ad-hoc scheduler execution."""

import os
import sys
from pathlib import Path

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import json
import logging
from http.server import HTTPServer, SimpleHTTPRequestHandler
from src.main import run_pipeline, save_json

logger = logging.getLogger("kdrb_portal_server")

MAX_BODY_BYTES = 65536  # 64 KB limit to prevent memory exhaustion


class KDRBPortalRequestHandler(SimpleHTTPRequestHandler):
    """Serves static UI files and provides a secure local /api/run-adhoc endpoint."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("directory", str(REPO_ROOT))
        super().__init__(*args, **kwargs)

    def do_POST(self):
        if self.path != "/api/run-adhoc":
            self._send_json(404, {"status": "error", "message": "Endpoint not found"})
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0

        if content_length > MAX_BODY_BYTES:
            self._send_json(413, {"status": "error", "message": "Payload exceeds maximum allowed size"})
            return

        payload = {}
        if content_length > 0:
            raw_body = self.rfile.read(content_length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
                if not isinstance(payload, dict):
                    self._send_json(400, {"status": "error", "message": "JSON payload must be an object"})
                    return
            except Exception:
                self._send_json(400, {"status": "error", "message": "Invalid JSON body"})
                return

        config_path = payload.get("config_path") or "config.json"
        state_path = payload.get("state_path") or "seen_listings.json"
        is_test = bool(payload.get("test_only", True))

        # Prevent path traversal by restricting to workspace filenames
        if "/" in str(config_path) or "\\" in str(config_path) or ".." in str(config_path):
            config_path = "config.json"
        if "/" in str(state_path) or "\\" in str(state_path) or ".." in str(state_path):
            state_path = "seen_listings.json"

        # Persist config to disk only when not in test_only mode (prevents dirty git working tree conflicts)
        pipeline_kwargs = {
            "config_path": config_path,
            "state_path": state_path,
            "is_test": is_test,
            "is_adhoc": True,
        }
        if isinstance(payload.get("config"), dict):
            if not is_test or payload.get("persist_config") is True:
                save_json(config_path, payload["config"])
            else:
                pipeline_kwargs["config_override"] = payload["config"]

        # Apply optional local UI runtime keys (Resend / Domain / Recipient) for this execution
        env_overrides = {
            "RESEND_API_KEY": str(payload.get("resend_api_key") or "").strip(),
            "DOMAIN_API_KEY": str(payload.get("domain_api_key") or "").strip(),
            "RECIPIENT_EMAIL": str(payload.get("recipient_email") or "").strip(),
        }
        prev_env = {}
        for k, v in env_overrides.items():
            if v:
                prev_env[k] = os.environ.get(k)
                os.environ[k] = v

        try:
            result = run_pipeline(**pipeline_kwargs)
        finally:
            for k, old_val in prev_env.items():
                if old_val is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = old_val

        result["preview_url"] = "last_email_preview.html"
        status_code = 200 if result.get("status") in ("success", "dispatch_failed") else 500
        self._send_json(status_code, result)

    def _send_json(self, status_code: int, data: dict):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def run_server(port: int = 8080, host: str = "127.0.0.1"):
    server_address = (host, port)
    httpd = HTTPServer(server_address, KDRBPortalRequestHandler)
    logger.info(f"Serving Melbourne KDRB Portal on http://{host}:{port}")
    httpd.serve_forever()


if __name__ == "__main__":
    port_arg = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    run_server(port=port_arg)
