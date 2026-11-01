"""Local portal HTTP server supporting static UI hosting, feedback management, and ad-hoc scheduler execution."""

import os
import sys
import html
import json
import logging
import urllib.parse
from pathlib import Path
from http.server import HTTPServer, SimpleHTTPRequestHandler

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.main import run_pipeline, save_json
from src.feedback import record_feedback, load_feedback

logger = logging.getLogger("kdrb_portal_server")

MAX_BODY_BYTES = 65536  # 64 KB limit to prevent memory exhaustion

# Allowed public static assets - strictly protects .env, .git, and source code from disclosure
ALLOWED_STATIC_FILES = {
    "",
    "index.html",
    "last_email_preview.html",
    "config.json",
    "favicon.ico",
}


class KDRBPortalRequestHandler(SimpleHTTPRequestHandler):
    """Serves static UI files, feedback action hooks, and provides secure local API endpoints."""
    request_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("directory", str(REPO_ROOT))
        super().__init__(*args, **kwargs)

    def end_headers(self):
        """Applies comprehensive security headers to all responses."""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://fonts.googleapis.com https://fonts.gstatic.com; "
            "connect-src 'self' https://api.github.com; "
            "img-src 'self' https: data:;",
        )
        try:
            super().end_headers()
        except AttributeError:
            pass

    def _validate_host_header(self) -> bool:
        """Protects against DNS Rebinding attacks by verifying the Host header."""
        host = (self.headers.get("Host") or "").strip()
        if not host:
            return True  # Internal handler invocations
        host_name = host.split(":")[0].strip().lower()
        return host_name in ("127.0.0.1", "localhost", "0.0.0.0", "testserver")

    def do_GET(self):
        if not self._validate_host_header():
            self._send_json(400, {"status": "error", "message": "Invalid Host header (DNS rebinding protection)"})
            return

        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/feedback":
            self._handle_feedback_get(parsed)
            return
        elif parsed.path == "/api/feedback":
            feedback_data = load_feedback()
            self._send_json(200, {"status": "success", "data": feedback_data})
            return

        # Restrict static file serving to allowed public UI assets only (prevents .env / .git / source exposure)
        clean_path = parsed.path.lstrip("/")
        if clean_path not in ALLOWED_STATIC_FILES:
            self._send_html(403, self._render_forbidden_html("Access to this resource is forbidden."))
            return

        super().do_GET()

    def do_POST(self):
        if not self._validate_host_header():
            self._send_json(400, {"status": "error", "message": "Invalid Host header (DNS rebinding protection)"})
            return

        if self.path == "/api/feedback":
            self._handle_feedback_post()
            return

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
        feedback_path = payload.get("feedback_path") or "property_feedback.json"
        is_test = bool(payload.get("test_only", True))

        # Prevent path traversal by restricting to workspace filenames
        if "/" in str(config_path) or "\\" in str(config_path) or ".." in str(config_path):
            config_path = "config.json"
        if "/" in str(state_path) or "\\" in str(state_path) or ".." in str(state_path):
            state_path = "seen_listings.json"
        if "/" in str(feedback_path) or "\\" in str(feedback_path) or ".." in str(feedback_path):
            feedback_path = "property_feedback.json"

        # Persist config to disk only when not in test_only mode (prevents dirty git working tree conflicts)
        pipeline_kwargs = {
            "config_path": config_path,
            "state_path": state_path,
            "is_test": is_test,
            "is_adhoc": True,
        }
        if "feedback_path" in payload:
            pipeline_kwargs["feedback_path"] = feedback_path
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

    def _handle_feedback_get(self, parsed):
        """Processes 1-click feedback links from email digests and serves a confirmation page."""
        # Block cross-site embedding CSRF (e.g. malicious <img src="http://127.0.0.1:8080/feedback?action=dislike...">)
        sec_dest = (self.headers.get("Sec-Fetch-Dest") or "").strip().lower()
        if sec_dest in ("image", "script", "style", "iframe", "video", "audio", "track"):
            self._send_html(403, self._render_feedback_error_html("Cross-site embedded feedback actions are forbidden."))
            return

        query_params = urllib.parse.parse_qs(parsed.query)
        action = (query_params.get("action", [""])[0]).lower().strip()
        address = query_params.get("address", [""])[0].strip()
        suburb = query_params.get("suburb", [""])[0].strip()
        postcode = query_params.get("postcode", [""])[0].strip()
        listing_id = query_params.get("id", [""])[0].strip()
        notes = query_params.get("notes", [""])[0].strip()

        if not action or action not in ("like", "dislike", "undo", "remove"):
            self._send_html(
                400,
                self._render_feedback_error_html("Invalid feedback action. Action must be 'like', 'dislike', or 'undo'."),
            )
            return

        success, message, _ = record_feedback(
            action=action,
            address=address,
            suburb=suburb,
            postcode=postcode,
            listing_id=listing_id,
            notes=notes,
        )

        html_body = self._render_feedback_html(
            action=action,
            address=address,
            suburb=suburb,
            postcode=postcode,
            listing_id=listing_id,
            success=success,
            message=message,
        )
        self._send_html(200 if success else 500, html_body)

    def _handle_feedback_post(self):
        """Processes programmatic feedback requests from the Control Panel UI."""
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

        action = str(payload.get("action") or "").strip().lower()
        address = str(payload.get("address") or "").strip()
        suburb = str(payload.get("suburb") or "").strip()
        postcode = str(payload.get("postcode") or "").strip()
        listing_id = str(payload.get("id") or "").strip()
        notes = str(payload.get("notes") or "").strip()

        success, message, store = record_feedback(
            action=action,
            address=address,
            suburb=suburb,
            postcode=postcode,
            listing_id=listing_id,
            notes=notes,
        )
        status_code = 200 if success else 400
        self._send_json(
            status_code,
            {
                "status": "success" if success else "error",
                "message": message,
                "data": store,
            },
        )

    def _render_feedback_html(
        self,
        action: str,
        address: str,
        suburb: str,
        postcode: str,
        listing_id: str,
        success: bool,
        message: str,
    ) -> str:
        """Renders an attractive, responsive confirmation page for 1-click email actions."""
        addr_esc = html.escape(address or "Selected Property")
        suburb_esc = html.escape(suburb or "Melbourne SE")
        postcode_esc = html.escape(postcode or "")
        id_esc = html.escape(listing_id or "N/A")
        msg_esc = html.escape(message)

        q_addr = urllib.parse.quote_plus(address)
        q_suburb = urllib.parse.quote_plus(suburb)
        q_postcode = urllib.parse.quote_plus(postcode)
        q_id = urllib.parse.quote_plus(listing_id)

        undo_url = f"/feedback?action=undo&address={q_addr}&suburb={q_suburb}&postcode={q_postcode}&id={q_id}"
        like_url = f"/feedback?action=like&address={q_addr}&suburb={q_suburb}&postcode={q_postcode}&id={q_id}"
        dislike_url = f"/feedback?action=dislike&address={q_addr}&suburb={q_suburb}&postcode={q_postcode}&id={q_id}"

        if action == "like":
            badge_class = "bg-emerald-500/10 text-emerald-400 border-emerald-500/20"
            badge_icon = "👍"
            badge_text = "SHORTLISTED"
            title = "Property Shortlisted!"
            subtitle = "This property has been saved to your personal shortlist and will continue to appear in upcoming daily 6:00 AM alerts."
            switch_btn = f'<a href="{dislike_url}" class="px-4 py-2 rounded-lg bg-rose-950/40 text-rose-300 border border-rose-800 text-xs font-semibold hover:bg-rose-900/60 transition-all">Switch to Dislike 👎</a>'
        elif action == "dislike":
            badge_class = "bg-rose-500/10 text-rose-400 border-rose-500/20"
            badge_icon = "👎"
            badge_text = "DISMISSED"
            title = "Property Dismissed!"
            subtitle = "This property has been removed and will no longer appear in ongoing daily alert emails across all portals."
            switch_btn = f'<a href="{like_url}" class="px-4 py-2 rounded-lg bg-emerald-950/40 text-emerald-300 border border-emerald-800 text-xs font-semibold hover:bg-emerald-900/60 transition-all">Switch to Shortlist 👍</a>'
        else:
            badge_class = "bg-slate-500/10 text-slate-400 border-slate-500/20"
            badge_icon = "↩️"
            badge_text = "RESET"
            title = "Preferences Reset"
            subtitle = "Feedback preferences for this property have been cleared."
            switch_btn = ""

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(title)} — Melbourne KDRB Finder</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>body {{ font-family: 'Plus Jakarta Sans', sans-serif; }}</style>
</head>
<body class="bg-slate-950 text-slate-100 min-h-screen flex items-center justify-center p-4">
  <div class="max-w-md w-full bg-slate-900 border border-slate-800 rounded-2xl p-6 sm:p-8 shadow-2xl text-center">
    <!-- Status Badge -->
    <div class="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider mb-4 border {badge_class}">
      <span>{badge_icon}</span>
      <span>{badge_text}</span>
    </div>

    <!-- Title & Subtitle -->
    <h1 class="text-2xl font-extrabold text-white tracking-tight mb-2">{html.escape(title)}</h1>
    <p class="text-slate-400 text-xs sm:text-sm leading-relaxed mb-6">{subtitle}</p>

    <!-- Property Details Card -->
    <div class="bg-slate-950/80 border border-slate-800/80 rounded-xl p-4 mb-6 text-left">
      <div class="text-xs uppercase tracking-wider text-slate-500 font-semibold mb-1">Target Property</div>
      <div class="text-sm font-bold text-slate-200">{addr_esc}</div>
      <div class="text-xs text-slate-400">{suburb_esc} VIC {postcode_esc}</div>
      <div class="mt-2 pt-2 border-t border-slate-800/80 flex justify-between items-center text-[11px] text-slate-500">
        <span>Listing ID: <code class="text-slate-400">{id_esc}</code></span>
        <span class="text-emerald-400 font-medium">✓ Stored persistently</span>
      </div>
    </div>

    <!-- Actions -->
    <div class="flex flex-col sm:flex-row items-center justify-center gap-3">
      {switch_btn}
      <a href="{undo_url}" class="px-4 py-2 rounded-lg bg-slate-800 text-slate-300 border border-slate-700 text-xs font-semibold hover:bg-slate-700 transition-all">
        Undo Choice
      </a>
      <a href="/" class="px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-bold hover:bg-blue-500 transition-all">
        Open Control Panel →
      </a>
    </div>

    <div class="mt-6 text-[11px] text-slate-500">
      Melbourne KDRB &amp; Lot Intelligence Scanner • You can close this window at any time.
    </div>
  </div>
</body>
</html>"""

    def _render_feedback_error_html(self, error_message: str) -> str:
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Feedback Error — Melbourne KDRB Finder</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>body {{ font-family: system-ui, sans-serif; }}</style>
</head>
<body class="bg-slate-950 text-slate-100 min-h-screen flex items-center justify-center p-4">
  <div class="max-w-md w-full bg-slate-900 border border-rose-900/50 rounded-2xl p-6 text-center">
    <div class="text-3xl mb-3">⚠️</div>
    <h1 class="text-xl font-bold text-white mb-2">Feedback Action Error</h1>
    <p class="text-slate-400 text-xs mb-6">{html.escape(error_message)}</p>
    <a href="/" class="px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-bold hover:bg-blue-500">Return to Control Panel</a>
  </div>
</body>
</html>"""

    def _render_forbidden_html(self, reason: str = "Access Forbidden") -> str:
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>403 Forbidden</title>
  <style>body {{ font-family: system-ui, sans-serif; background: #020617; color: #f8fafc; padding: 40px; text-align: center; }}</style>
</head>
<body>
  <h1>403 Forbidden</h1>
  <p>{html.escape(reason)}</p>
  <p><a href="/" style="color: #38bdf8;">Return to Control Panel</a></p>
</body>
</html>"""

    def _send_html(self, status_code: int, html_content: str):
        body = html_content.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status_code: int, data: dict):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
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
