"""Comprehensive defensive security audit test suite.

Verifies:
- Information Disclosure prevention (blocking .env, .git, and source code).
- DNS Rebinding protection via Host header validation.
- Cross-Site Request Forgery (CSRF) & image embedding mitigation on GET /feedback.
- Security response headers (CSP, X-Frame-Options, Cache-Control, Referrer-Policy, nosniff).
- Subprocess option injection defenses in HTTP/2 curl transport.
"""

import io
import json
import urllib.parse
from unittest.mock import patch
import pytest

from src.server import KDRBPortalRequestHandler
from src.fetcher import DomainFetcher
from src.feedback import load_feedback


class TestServerSecurityAudit:
    """Verifies that local server defenses prevent unauthorized access and CSRF."""

    def _create_handler(self, path: str, method: str = "GET", headers: dict = None, body: bytes = b""):
        handler = KDRBPortalRequestHandler.__new__(KDRBPortalRequestHandler)
        handler.path = path
        handler.headers = headers or {}
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        handler.status = 200
        handler.response_headers = {}

        def mock_send_response(code):
            handler.status = code

        def mock_send_header(k, v):
            handler.response_headers[k] = v

        handler.send_response = mock_send_response
        handler.send_header = mock_send_header
        return handler

    def test_sensitive_files_access_forbidden(self):
        """Attacker attempting to access .env, git config, or python source must receive 403 Forbidden."""
        blocked_paths = [
            "/.env",
            "/.env.example",
            "/.git/config",
            "/.git/HEAD",
            "/src/server.py",
            "/src/main.py",
            "/tests/test_notifier.py",
            "/package.json",
            "/requirements.txt",
        ]
        for p in blocked_paths:
            handler = self._create_handler(p, method="GET", headers={"Host": "127.0.0.1:8080"})
            handler.do_GET()
            assert handler.status == 403, f"Expected 403 for sensitive path {p}, got {handler.status}"
            body = handler.wfile.getvalue().decode("utf-8")
            assert "403 Forbidden" in body or "forbidden" in body.lower()

    def test_allowed_static_files_permitted(self):
        """Publicly needed UI files must be permitted."""
        for p in ["/", "/index.html", "/config.json"]:
            handler = self._create_handler(p, method="GET", headers={"Host": "127.0.0.1:8080"})
            with patch("http.server.SimpleHTTPRequestHandler.do_GET") as mock_super:
                handler.do_GET()
                assert mock_super.called or handler.status in (200, 304)

    def test_dns_rebinding_protection_rejects_untrusted_host(self):
        """Requests with untrusted Host headers (e.g. attacker domain rebinding to 127.0.0.1) must be rejected."""
        handler = self._create_handler(
            "/api/feedback",
            method="GET",
            headers={"Host": "evil-attacker-rebinding.com:8080"},
        )
        handler.do_GET()
        assert handler.status == 400
        body = json.loads(handler.wfile.getvalue().decode("utf-8"))
        assert "DNS rebinding" in body.get("message", "")

    def test_csrf_cross_site_image_embedding_rejected(self, tmp_path):
        """An attacker webpage embedding <img src='http://127.0.0.1:8080/feedback?action=dislike...'> must be blocked."""
        feedback_file = str(tmp_path / "security_feedback.json")
        with patch("src.server.record_feedback") as mock_record:
            # Browser sends Sec-Fetch-Dest: image when requested via <img>
            handler = self._create_handler(
                "/feedback?action=dislike&address=18%20Sovereign%20Way&suburb=Wantirna%20South",
                method="GET",
                headers={
                    "Host": "127.0.0.1:8080",
                    "Sec-Fetch-Dest": "image",
                    "Sec-Fetch-Site": "cross-site",
                },
            )
            handler.do_GET()
            assert handler.status == 403
            assert not mock_record.called, "Feedback must NOT be recorded on cross-site embedded requests"

    def test_legitimate_browser_navigation_on_feedback_succeeds(self, tmp_path):
        """Top-level user navigation from email (Sec-Fetch-Dest: document) must be allowed."""
        feedback_file = str(tmp_path / "security_feedback.json")
        with patch.dict("os.environ", {"FEEDBACK_STORE_PATH": feedback_file}):
            handler = self._create_handler(
                "/feedback?action=like&address=18%20Sovereign%20Way&suburb=Wantirna%20South",
                method="GET",
                headers={
                    "Host": "127.0.0.1:8080",
                    "Sec-Fetch-Dest": "document",
                    "Sec-Fetch-Site": "cross-site",
                },
            )
            handler.do_GET()
            assert handler.status == 200
            body = handler.wfile.getvalue().decode("utf-8")
            assert "Property Shortlisted!" in body

    def test_security_headers_present_on_all_responses(self):
        """Responses must include modern defensive security headers."""
        handler = self._create_handler("/api/feedback", method="GET", headers={"Host": "127.0.0.1:8080"})
        handler.do_GET()

        headers = handler.response_headers
        assert headers.get("X-Frame-Options") == "DENY"
        assert headers.get("X-Content-Type-Options") == "nosniff"
        assert headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        assert headers.get("Cache-Control") == "no-store, max-age=0"
        assert "default-src" in headers.get("Content-Security-Policy", "")
        assert "connect-src 'self' https://api.github.com" in headers.get("Content-Security-Policy", "")


class TestFetcherSecurityAudit:
    """Verifies that external transport clients validate URLs and prevent flag/argument injection."""

    def test_curl_option_injection_prevented(self):
        fetcher = DomainFetcher()
        # Malicious URL formatted as a command-line option
        malicious_url = "--output=/tmp/evil.txt"
        res = fetcher._fetch_via_http2_tls(malicious_url)
        assert res is None, "Non-HTTP/HTTPS URLs formatted as flags must be rejected before executing curl"

    def test_playwright_rejects_non_http_urls(self):
        fetcher = DomainFetcher()
        res = fetcher._fetch_via_playwright_browser("file:///etc/passwd")
        assert res is None, "Non-HTTP/HTTPS URLs must be rejected"
