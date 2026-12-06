"""Unit and integration test suite for the Ad-Hoc On-Demand Scheduler feature.

Covers:
1. CLI --adhoc flag and ADHOC_RUN env variable execution
2. Ad-hoc bypass of daily silence/deduplication suppression
3. Ad-hoc 0-match check-in email in silence mode
4. [AD-HOC NOW] email subject badge formatting
5. Local HTTP portal server (/api/run-adhoc) happy path, malformed payloads, and security guards
6. UI index.html ad-hoc button and anti-stampede / XSS hardening verification
"""

import io
import re
import json
import shutil
import subprocess
import threading
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest
import requests

from src.models import RawListing
from src.main import main, run_pipeline
from src.notifier import EmailNotifier
from src.server import KDRBPortalRequestHandler, MAX_BODY_BYTES


@pytest.fixture
def sample_config(tmp_path):
    config_path = tmp_path / "config.json"
    data = {
        "min_land_size": 650,
        "max_price": 1100000,
        "min_price": 500000,
        "preferred_facing_direction": "North",
        "property_types": ["house", "land"],
        "alert_mode": "silence",
        "suburbs": [
            {"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250}
        ],
        "localities": ["Harcrest Estate"],
        "builder_models": [
            {
                "builder": "Metricon",
                "model": "Nouvelle 57",
                "squares": 57,
                "sqm": 530.0,
                "min_width": 16.0,
                "min_depth": 36.0,
                "turnkey_cost": 1300000.0,
            }
        ],
    }
    config_path.write_text(json.dumps(data))
    return config_path


@pytest.fixture
def sample_qualified_listing():
    return RawListing(
        id="adhoc-ws-001",
        title="Harcrest Estate North-Facing KDRB Site",
        address="18 Sovereign Way",
        street_number="18",
        street_name="Sovereign Way",
        suburb="Wantirna South",
        postcode="3152",
        price_display="$990,000 - $1,050,000",
        price_min=990000.0,
        price_max=1050000.0,
        land_size_sqm=760.0,
        estimated_frontage=18.0,
        estimated_depth=42.2,
        is_frontage_estimated=False,
        is_rectangular=True,
        facing_direction="North",
        property_type="house",
        sale_method="Private Sale",
        status="Available",
        agency_name="Barry Plant",
        listing_url="https://www.domain.com.au/adhoc-ws-001",
        photo_url="https://images.domain.com/ws001.jpg",
        description="Prime rectangular block in Harcrest Estate facing north.",
        listed_date="Today",
    )


class TestAdhocPipelineExecution:
    """Tests --adhoc CLI execution and silence/deduplication override behavior."""

    def test_adhoc_cli_flag_overrides_seen_listings_in_silence_mode(
        self, tmp_path, sample_config, sample_qualified_listing
    ):
        # Arrange: Listing is ALREADY in seen_listings.json and alert_mode is "silence".
        # A normal scheduled run would dispatch 0 properties, but --adhoc must dispatch immediately.
        state_path = tmp_path / "seen_listings.json"
        state_path.write_text(
            json.dumps({"adhoc-ws-001": {"first_seen": "2026-10-25T00:00:00Z", "address": "18 Sovereign Way"}})
        )

        # Act: Execute main() with --adhoc flag
        with patch(
            "sys.argv",
            ["main.py", "--config", str(sample_config), "--state", str(state_path), "--adhoc"],
        ), patch(
            "src.main.DomainFetcher.fetch_suburb_listings", return_value=[sample_qualified_listing]
        ), patch(
            "src.notifier.requests.post"
        ) as mock_resend_post, patch.dict(
            "os.environ", {"RESEND_API_KEY": "re_adhoc_key", "RECIPIENT_EMAIL": "buyer@example.com"}
        ):
            mock_resend_post.return_value = MagicMock(status_code=200)
            main()

        # Assert: Email must be dispatched with [AD-HOC NOW] badge and the qualified listing
        assert mock_resend_post.called
        payload = mock_resend_post.call_args[1]["json"]
        assert "[AD-HOC NOW]" in payload["subject"]
        assert "1 Qualified KDRB & Vacant Lots" in payload["subject"]
        assert "18 Sovereign Way" in payload["html"]

    def test_adhoc_env_var_triggers_adhoc_mode(self, tmp_path, sample_config, sample_qualified_listing):
        # Arrange: ADHOC_RUN=true environment variable (used by GitHub Actions workflow_dispatch)
        state_path = tmp_path / "seen_listings.json"

        # Act
        with patch(
            "sys.argv", ["main.py", "--config", str(sample_config), "--state", str(state_path)]
        ), patch(
            "src.main.DomainFetcher.fetch_suburb_listings", return_value=[sample_qualified_listing]
        ), patch(
            "src.main.EmailNotifier.dispatch_alert", return_value=True
        ) as mock_dispatch, patch.dict(
            "os.environ", {"ADHOC_RUN": "true"}
        ):
            main()

        # Assert
        assert mock_dispatch.called
        assert mock_dispatch.call_args[1].get("is_adhoc_run") is True
        assert len(mock_dispatch.call_args[1]["properties"]) == 1

    def test_adhoc_zero_matches_in_silence_mode_sends_confirmation_checkin(self, tmp_path, sample_config):
        # Arrange: 0 matching properties in "silence" mode, but run is ad-hoc
        state_path = tmp_path / "seen_listings.json"

        # Act
        with patch(
            "src.main.DomainFetcher.fetch_suburb_listings", return_value=[]
        ), patch(
            "src.notifier.requests.post"
        ) as mock_resend_post, patch.dict(
            "os.environ", {"RESEND_API_KEY": "re_adhoc_key", "RECIPIENT_EMAIL": "buyer@example.com"}
        ):
            mock_resend_post.return_value = MagicMock(status_code=200)
            result = run_pipeline(
                config_path=str(sample_config),
                state_path=str(state_path),
                is_test=False,
                is_adhoc=True,
            )

        # Assert: Sends ad-hoc confirmation email rather than silently skipping
        assert result["status"] == "success"
        assert result["adhoc"] is True
        assert result["qualified_count"] == 0
        assert mock_resend_post.called
        payload = mock_resend_post.call_args[1]["json"]
        assert "⚡ [AD-HOC NOW] KDRB Intelligence Active: 0 New Matches Today" in payload["subject"]

    def test_github_actions_exits_with_code_1_when_email_dispatch_fails(self, tmp_path, sample_config):
        """Verifies main() calls sys.exit(1) in GitHub Actions if RESEND_API_KEY is missing so CI turns Red instead of Green."""
        state_path = tmp_path / "seen_listings.json"
        with patch(
            "sys.argv", ["main.py", "--config", str(sample_config), "--state", str(state_path), "--adhoc"]
        ), patch(
            "src.main.DomainFetcher.fetch_suburb_listings", return_value=[]
        ), patch.dict(
            "os.environ", {"GITHUB_ACTIONS": "true", "RESEND_API_KEY": "", "RECIPIENT_EMAIL": ""}, clear=False
        ):
            with pytest.raises(SystemExit) as exc_info:
                main()
            assert exc_info.value.code == 1

    def test_config_recipient_email_fallback_dispatches_via_resend(
        self, tmp_path, sample_config, sample_qualified_listing
    ):
        """Verifies recipient_email saved in config.json from the UI is used when RECIPIENT_EMAIL env var is unset."""
        cfg = json.loads(sample_config.read_text(encoding="utf-8"))
        cfg["recipient_email"] = "ui-configured@example.com"
        sample_config.write_text(json.dumps(cfg))
        state_path = tmp_path / "seen_listings.json"

        with patch(
            "src.main.DomainFetcher.fetch_suburb_listings", return_value=[sample_qualified_listing]
        ), patch(
            "src.notifier.requests.post"
        ) as mock_resend_post, patch.dict(
            "os.environ", {"RESEND_API_KEY": "re_from_secret", "RECIPIENT_EMAIL": ""}, clear=False
        ):
            mock_resend_post.return_value = MagicMock(status_code=200)
            result = run_pipeline(
                config_path=str(sample_config),
                state_path=str(state_path),
                is_test=True,
                is_adhoc=True,
            )

        assert result["status"] == "success"
        assert result["email_sent_via_resend"] is True
        assert mock_resend_post.call_args[1]["json"]["to"] == ["ui-configured@example.com"]


class TestLocalPortalAdhocServer:
    """Tests the local HTTP server /api/run-adhoc endpoint for security and reliability."""

    def _simulate_post_request(self, path: str, body_bytes: bytes, content_length_header=None):
        handler = KDRBPortalRequestHandler.__new__(KDRBPortalRequestHandler)
        handler.path = path
        length_str = (
            str(content_length_header) if content_length_header is not None else str(len(body_bytes))
        )
        handler.headers = {"Content-Length": length_str, "Content-Type": "application/json"}
        handler.rfile = io.BytesIO(body_bytes)
        handler.wfile = io.BytesIO()
        handler.Status = None
        handler.ResponseHeaders = {}

        def mock_send_response(code):
            handler.Status = code

        def mock_send_header(k, v):
            handler.ResponseHeaders[k] = v

        handler.send_response = mock_send_response
        handler.send_header = mock_send_header
        handler.end_headers = lambda: None

        handler.do_POST()
        response_data = json.loads(handler.wfile.getvalue().decode("utf-8"))
        return handler.Status, response_data

    def test_server_post_run_adhoc_happy_path(self, sample_config, sample_qualified_listing):
        # Arrange
        body = json.dumps({"test_only": True}).encode("utf-8")

        # Act
        with patch("src.server.run_pipeline") as mock_run:
            mock_run.return_value = {
                "status": "success",
                "adhoc": True,
                "qualified_count": 3,
                "brand_new_count": 1,
                "dispatched_count": 3,
                "dispatched": True,
            }
            status_code, data = self._simulate_post_request("/api/run-adhoc", body)

        # Assert
        assert status_code == 200
        assert data["status"] == "success"
        assert data["adhoc"] is True
        assert data["qualified_count"] == 3
        assert data["preview_url"] == "last_email_preview.html"
        mock_run.assert_called_once_with(
            config_path="config.json",
            state_path="seen_listings.json",
            is_test=True,
            is_adhoc=True,
        )

    def test_server_prevents_path_traversal_attack(self):
        # Arrange: Malicious payload attempting path traversal on config_path & state_path
        body = json.dumps(
            {
                "config_path": "../../etc/passwd",
                "state_path": "../secret.json",
                "test_only": True,
            }
        ).encode("utf-8")

        # Act
        with patch("src.server.run_pipeline") as mock_run:
            mock_run.return_value = {"status": "success", "adhoc": True}
            status_code, _ = self._simulate_post_request("/api/run-adhoc", body)

        # Assert: Paths must be sanitized back to safe defaults
        assert status_code == 200
        mock_run.assert_called_once_with(
            config_path="config.json",
            state_path="seen_listings.json",
            is_test=True,
            is_adhoc=True,
        )

    def test_server_rejects_oversized_payload_413(self):
        # Arrange: Content-Length exceeds 64 KB limit
        status_code, data = self._simulate_post_request(
            "/api/run-adhoc", b"{}", content_length_header=MAX_BODY_BYTES + 100
        )

        # Assert
        assert status_code == 413
        assert data["status"] == "error"

    def test_server_rejects_malformed_json_400(self):
        # Arrange: Invalid JSON body
        status_code, data = self._simulate_post_request("/api/run-adhoc", b"{not-valid-json")

        # Assert
        assert status_code == 400
        assert data["status"] == "error"

    def test_server_rejects_unknown_post_endpoint_404(self):
        # Arrange
        status_code, data = self._simulate_post_request("/api/unknown-action", b"{}")

        # Assert
        assert status_code == 404
        assert data["status"] == "error"


class TestUIAdhocButtonAndSecurity:
    """Verifies index.html contains the Ad-Hoc button, handler, and security guards."""

    def test_index_html_has_adhoc_button_and_handler(self):
        # Arrange
        html_path = Path(__file__).resolve().parent.parent / "index.html"
        content = html_path.read_text(encoding="utf-8")

        # Assert: Button and JS function exist with anti-stampede and URL encoding guards
        assert 'id="btn-run-adhoc"' in content
        assert 'onclick="runAdhocSchedulerNow()"' in content
        assert "async function runAdhocSchedulerNow()" in content
        assert 'fetch("/api/run-adhoc"' in content
        assert "encodeURIComponent(owner)" in content
        assert "encodeURIComponent(repo)" in content
        assert "btn.disabled = true" in content

    def test_workflow_dispatch_payload_never_sends_unexpected_inputs_422(self):
        """Regression test for HTTP 422 'Unexpected inputs provided: [\"adhoc_mode\"]'."""
        root_dir = Path(__file__).resolve().parent.parent
        html_content = (root_dir / "index.html").read_text(encoding="utf-8")
        workflow_content = (root_dir / ".github" / "workflows" / "daily_alert.yml").read_text(encoding="utf-8")

        # index.html must send clean { ref: "main" } without 'adhoc_mode' inputs
        assert "adhoc_mode" not in html_content
        assert 'JSON.stringify({ ref: "main" })' in html_content

        # daily_alert.yml must derive ADHOC_RUN directly from github.event_name == 'workflow_dispatch'
        assert "ADHOC_RUN: ${{ github.event_name == 'workflow_dispatch' && 'true' || 'false' }}" in workflow_content
        assert "adhoc_mode" not in workflow_content

    def test_github_actions_automated_alerts_disabled(self):
        """Verifies that automated GitHub Actions daily schedule and job execution are disabled."""
        root_dir = Path(__file__).resolve().parent.parent
        workflow_content = (root_dir / ".github" / "workflows" / "daily_alert.yml").read_text(encoding="utf-8")

        non_comment_lines = [
            line.strip()
            for line in workflow_content.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        # No active cron / schedule trigger
        assert not any(line.startswith("schedule:") for line in non_comment_lines)
        assert not any("cron:" in line for line in non_comment_lines)
        # Job execution explicitly disabled as defense-in-depth
        assert "if: false" in non_comment_lines

    def test_server_post_run_adhoc_full_e2e_unmocked_pipeline(self, tmp_path, sample_config):
        """Executes a full POST /api/run-adhoc through KDRBPortalRequestHandler -> run_pipeline -> DomainFetcher (live __NEXT_DATA__ feed) -> PropertyEvaluator -> EmailNotifier, and verifies test_only=True does not overwrite config.json on disk."""
        cfg_data = json.loads(sample_config.read_text(encoding="utf-8"))
        # Modify in-memory config sent in POST payload to verify disk config.json is NOT overwritten in test_only mode
        modified_cfg = dict(cfg_data, max_price=1150000)
        body_bytes = json.dumps({"config": modified_cfg, "test_only": True}).encode("utf-8")

        next_data_payload = {
            "props": {
                "pageProps": {
                    "componentProps": {
                        "listingsMap": {
                            "201999111": {
                                "id": 201999111,
                                "listingModel": {
                                    "id": 201999111,
                                    "url": "/24-harcrest-boulevard-wantirna-south-vic-3152-201999111",
                                    "price": "$990,000 - $1,050,000",
                                    "headline": "North-Facing 780sqm Rectangular Block in Harcrest Estate with 18m Frontage",
                                    "address": {
                                        "street": "24 Harcrest Boulevard",
                                        "suburb": "WANTIRNA SOUTH",
                                        "state": "VIC",
                                        "postcode": "3152",
                                    },
                                    "features": {"propertyType": "house", "landSize": 780},
                                    "tags": {"tagText": "Private Sale"},
                                    "branding": {"agencyName": "Barry Plant Wantirna"},
                                    "images": ["https://bucket-api.domain.com.au/v1/bucket/image/live1.jpg"],
                                },
                            }
                        }
                    }
                }
            }
        }
        live_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data_payload)}</script></head></html>'

        handler = KDRBPortalRequestHandler.__new__(KDRBPortalRequestHandler)
        handler.path = "/api/run-adhoc"
        handler.headers = {"Content-Length": str(len(body_bytes)), "Content-Type": "application/json"}
        handler.rfile = io.BytesIO(body_bytes)
        handler.wfile = io.BytesIO()
        handler.Status = None
        handler.ResponseHeaders = {}
        handler.send_response = lambda code: setattr(handler, "Status", code)
        handler.send_header = lambda k, v: handler.ResponseHeaders.__setitem__(k, v)
        handler.end_headers = lambda: None

        with patch("os.getcwd", return_value=str(tmp_path)), patch(
            "src.fetcher.requests.get", return_value=MagicMock(status_code=200, text=live_html)
        ), patch.dict("os.environ", {"DOMAIN_API_KEY": "", "RESEND_API_KEY": ""}, clear=False):
            handler.do_POST()

        assert handler.Status == 200
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        assert payload["status"] == "success"
        assert payload["adhoc"] is True
        assert payload["qualified_count"] == 1
        assert payload["is_sample_feed"] is False
        assert payload["preview_url"] == "last_email_preview.html"
        # Verify test_only=True did NOT overwrite config.json on disk (remains 1100000, not 1150000)
        assert json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))["max_price"] == 1100000
        preview_file = tmp_path / "last_email_preview.html"
        assert preview_file.exists()
        preview_html = preview_file.read_text(encoding="utf-8")
        assert "24 Harcrest Boulevard" in preview_html
        assert "Live Market Feed Active" in preview_html

    def test_synthetic_sample_listings_never_pollute_seen_listings_db(self, tmp_path, sample_config, sample_qualified_listing):
        """PO-1 Regression test: Synthetic sample listings (domain.com.au/sample-*) must never be persisted to seen_listings.json, and repo seen_listings.json must be free of fake IDs."""
        repo_seen_path = Path(__file__).resolve().parent.parent / "seen_listings.json"
        repo_seen_data = json.loads(repo_seen_path.read_text(encoding="utf-8"))
        for fake_id in ("ws-101", "ws-102", "gw-201", "wh-301", "row-401", "wan-501", "lys-601"):
            assert fake_id not in repo_seen_data

        state_path = tmp_path / "seen_listings.json"
        sample_qualified_listing.id = "ws-101"
        sample_qualified_listing.listing_url = "https://www.domain.com.au/sample-ws-101"

        with patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[sample_qualified_listing]), patch(
            "src.main.EmailNotifier.dispatch_alert", return_value=True
        ):
            run_pipeline(
                config_path=str(sample_config),
                state_path=str(state_path),
                is_test=False,
                is_adhoc=True,
            )

        saved_db = json.loads(state_path.read_text(encoding="utf-8"))
        assert "ws-101" not in saved_db


class TestUIJavaScriptRuntimeExecution:
    """Executes the actual JavaScript button handlers from index.html inside Node.js
    against a strict GitHub REST API simulator that enforces HTTP 422 on unexpected workflow inputs.
    """

    @staticmethod
    def _extract_index_js() -> str:
        html_path = Path(__file__).resolve().parent.parent / "index.html"
        html_text = html_path.read_text(encoding="utf-8")
        match = re.search(r"<script>([\s\S]*?)</script>", html_text)
        assert match, "Could not find inline <script> in index.html"
        return match.group(1)

    def _run_js_scenario(self, scenario_js: str) -> dict:
        node_bin = shutil.which("node") or "/usr/local/bin/node"
        script_body = self._extract_index_js()

        harness = f"""
        const Elements = {{
          "gh-owner": {{ value: "test-owner", innerText: "", innerHTML: "", disabled: false }},
          "gh-repo": {{ value: "melbourne-kdrb-finder", innerText: "", innerHTML: "", disabled: false }},
          "gh-token": {{ value: "github_pat_12345", innerText: "", innerHTML: "", disabled: false }},
          "min-land": {{ value: "650" }},
          "max-price": {{ value: "1100000" }},
          "price-display": {{ innerText: "" }},
          "localities": {{ value: "Harcrest Estate, Sovereign Crest" }},
          "type-house": {{ checked: true }},
          "type-land": {{ checked: true }},
          "pref-private": {{ checked: true }},
          "facing-direction": {{ value: "North" }},
          "status-box": {{ className: "hidden", innerHTML: "" }},
          "btn-run-adhoc": {{
            disabled: false,
            innerHTML: "⚡ Run Scheduler Ad-Hoc Now",
            disabledHistory: []
          }}
        }};

        // Track disabled state transitions on btn-run-adhoc
        let _btnDisabled = false;
        Object.defineProperty(Elements["btn-run-adhoc"], "disabled", {{
          get() {{ return _btnDisabled; }},
          set(v) {{
            _btnDisabled = v;
            Elements["btn-run-adhoc"].disabledHistory.push(v);
          }}
        }});

        const Store = {{}};
        global.localStorage = {{
          getItem: (k) => Store[k] || null,
          setItem: (k, v) => {{ Store[k] = v; }}
        }};

        global.document = {{
          addEventListener: () => {{}},
          getElementById: (id) => Elements[id] || {{ value: "", innerHTML: "", checked: true }},
          querySelector: (sel) => ({{ value: "listing", checked: true }}),
          querySelectorAll: (sel) => [{{ value: "Wantirna South", checked: true }}]
        }};

        global.btoa = (str) => Buffer.from(str, "binary").toString("base64");
        global.atob = (b64) => Buffer.from(b64, "base64").toString("binary");

        const FetchCalls = [];

        // Strict GitHub API Simulator: rejects ANY inputs key on /dispatches with HTTP 422
        function validateGitHubWorkflowDispatch(bodyStr) {{
          const parsed = JSON.parse(bodyStr || "{{}}");
          const allowedTopKeys = ["ref", "inputs"];
          for (const k of Object.keys(parsed)) {{
            if (!allowedTopKeys.includes(k)) {{
              return {{ status: 422, body: {{ message: `Invalid request.\\n"${{k}}" is not a permitted key.` }} }};
            }}
          }}
          if (!parsed.ref) {{
            return {{ status: 422, body: {{ message: 'Invalid request.\\n"ref" wasn\\'t supplied.' }} }};
          }}
          if (parsed.inputs && Object.keys(parsed.inputs).length > 0) {{
            const unexpected = Object.keys(parsed.inputs);
            return {{
              status: 422,
              body: {{ message: `Unexpected inputs provided: ${{JSON.stringify(unexpected)}}` }}
            }};
          }}
          return {{ status: 204, body: null }};
        }}

        {script_body}

        (async () => {{
          {scenario_js}
        }})();
        """

        proc = subprocess.run(
            [node_bin, "-e", harness],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert proc.returncode == 0, f"Node JS execution failed: {proc.stderr}"
        return json.loads(proc.stdout.strip())

    def test_js_save_to_github_and_sync_from_github_roundtrip(self):
        """Tests Button 1 (saveToGitHub), Fetch From Repo (syncFromGitHub), and auto-load (loadLocalConfig) in Node.js."""
        result = self._run_js_scenario(
            """
            Elements["recipient-email"] = { value: "owner@example.com" };
            Elements["facing-direction"].value = "North Rear";
            Elements["pref-private"].checked = false;

            let savedDecodedConfig = null;
            global.fetch = async (url, opts = {}) => {
              FetchCalls.push({ url, method: opts.method || "GET", body: opts.body || null });
              if (url === "/config.json") {
                return {
                  status: 200,
                  json: async () => ({
                    min_land_size: 720,
                    max_price: 1200000,
                    preferred_facing_direction: "East",
                    prefer_private_sale: false,
                    recipient_email: "local-cfg@example.com"
                  })
                };
              }
              if (url.endsWith("/contents/config.json") && (!opts.method || opts.method === "GET")) {
                return {
                  status: 200,
                  json: async () => ({
                    sha: "sha123",
                    content: global.btoa(JSON.stringify({
                      min_land_size: 750,
                      max_price: 1150000,
                      preferred_facing_direction: "North Rear",
                      prefer_private_sale: false,
                      recipient_email: "synced@example.com"
                    }))
                  })
                };
              }
              if (url.endsWith("/contents/config.json") && opts.method === "PUT") {
                const bodyObj = JSON.parse(opts.body);
                savedDecodedConfig = JSON.parse(global.atob(bodyObj.content));
                return { status: 200, json: async () => ({ content: {} }) };
              }
              throw new Error("Unexpected URL: " + url);
            };

            const savedOk = await saveToGitHub();
            await syncFromGitHub();
            const syncedFacing = Elements["facing-direction"].value;
            const syncedEmail = Elements["recipient-email"].value;
            await loadLocalConfig();
            const localLoadedFacing = Elements["facing-direction"].value;

            console.log(JSON.stringify({
              savedOk,
              savedDecodedConfig,
              syncedFacing,
              syncedEmail,
              localLoadedFacing,
              statusHtml: Elements["status-box"].innerHTML
            }));
            """
        )

        assert result["savedOk"] is True
        assert result["savedDecodedConfig"]["recipient_email"] == "owner@example.com"
        assert result["savedDecodedConfig"]["preferred_facing_direction"] == "North Rear"
        assert result["savedDecodedConfig"]["prefer_private_sale"] is False
        assert result["syncedFacing"] == "North Rear"
        assert result["syncedEmail"] == "synced@example.com"
        assert result["localLoadedFacing"] == "East"

    def test_js_run_adhoc_now_button_cloud_and_local_succeeds_without_422(self):
        """Clicks '⚡ Run Scheduler Ad-Hoc Now' (runAdhocSchedulerNow) and verifies dual execution + anti-stampede lock + 0 HTTP 422 errors."""
        result = self._run_js_scenario(
            """
            global.fetch = async (url, opts = {}) => {
              FetchCalls.push({ url, method: opts.method || "GET", body: opts.body || null });
              if (url === "/api/run-adhoc") {
                return {
                  status: 200,
                  json: async () => ({ status: "success", adhoc: true, qualified_count: 6, preview_url: "last_email_preview.html" })
                };
              }
              if (url.endsWith("/contents/config.json") && (!opts.method || opts.method === "GET")) {
                return { status: 200, json: async () => ({ sha: "sha123" }) };
              }
              if (url.endsWith("/contents/config.json") && opts.method === "PUT") {
                return { status: 200, json: async () => ({ content: {} }) };
              }
              if (url.endsWith("/actions/workflows/daily_alert.yml/dispatches")) {
                const check = validateGitHubWorkflowDispatch(opts.body);
                return { status: check.status, json: async () => check.body };
              }
              throw new Error("Unexpected URL: " + url);
            };

            const ok = await runAdhocSchedulerNow();
            console.log(JSON.stringify({
              ok,
              statusHtml: Elements["status-box"].innerHTML,
              disabledHistory: Elements["btn-run-adhoc"].disabledHistory,
              finalDisabled: Elements["btn-run-adhoc"].disabled,
              calls: FetchCalls
            }));
            """
        )

        assert result["ok"] is True
        assert "Ad-Hoc Scheduler Triggered!" in result["statusHtml"]
        assert "Open Instant Local Preview (6 matches)" in result["statusHtml"]
        assert "422" not in result["statusHtml"]
        # Button must lock (true) at start and unlock (false) in finally block
        assert result["disabledHistory"] == [True, False]
        assert result["finalDisabled"] is False

        dispatch_calls = [c for c in result["calls"] if c["url"].endswith("/dispatches")]
        assert len(dispatch_calls) == 1
        assert json.loads(dispatch_calls[0]["body"]) == {"ref": "main"}

    def test_js_run_adhoc_now_button_falls_back_to_local_on_github_api_error(self):
        """Verifies that if GitHub API returns 403/422, runAdhocSchedulerNow still succeeds via local /api/run-adhoc fallback."""
        result = self._run_js_scenario(
            """
            global.fetch = async (url, opts = {}) => {
              if (url === "/api/run-adhoc") {
                return {
                  status: 200,
                  json: async () => ({ status: "success", adhoc: true, qualified_count: 6, preview_url: "last_email_preview.html" })
                };
              }
              if (url.endsWith("/contents/config.json")) {
                return { status: 200, json: async () => ({ sha: "sha123" }) };
              }
              if (url.endsWith("/actions/workflows/daily_alert.yml/dispatches")) {
                return { status: 403, json: async () => ({ message: "Resource not accessible by personal access token" }) };
              }
            };

            const ok = await runAdhocSchedulerNow();
            console.log(JSON.stringify({
              ok,
              statusHtml: Elements["status-box"].innerHTML
            }));
            """
        )

        assert result["ok"] is True
        assert "Local Ad-Hoc Scan Complete (6 matches)!" in result["statusHtml"]
        assert "Open Email Digest Preview" in result["statusHtml"]

    def test_js_run_adhoc_now_button_local_only_mode_without_github_creds(self):
        """Verifies clicking '⚡ Run Scheduler Ad-Hoc Now' without GitHub credentials executes local /api/run-adhoc."""
        result = self._run_js_scenario(
            """
            Elements["gh-owner"].value = "";
            Elements["gh-token"].value = "";

            global.fetch = async (url, opts = {}) => {
              FetchCalls.push({ url, method: opts.method || "GET" });
              if (url === "/api/run-adhoc") {
                return {
                  status: 200,
                  json: async () => ({ status: "success", adhoc: true, qualified_count: 4, preview_url: "last_email_preview.html" })
                };
              }
              throw new Error("Should not call GitHub API when credentials are empty");
            };

            const ok = await runAdhocSchedulerNow();
            console.log(JSON.stringify({
              ok,
              statusHtml: Elements["status-box"].innerHTML,
              calls: FetchCalls
            }));
            """
        )

        assert result["ok"] is True
        assert "4 qualified KDRB matches" in result["statusHtml"]
        assert len(result["calls"]) == 1
        assert result["calls"][0]["url"] == "/api/run-adhoc"

    def test_simulated_github_422_validator_catches_legacy_adhoc_mode_input(self):
        """Meta-test proving the GitHub API validator rejects the legacy { ref: 'main', inputs: { adhoc_mode: 'true' } } payload with HTTP 422."""
        result = self._run_js_scenario(
            """
            const badCheck = validateGitHubWorkflowDispatch(JSON.stringify({ ref: "main", inputs: { adhoc_mode: "true" } }));
            const goodCheck = validateGitHubWorkflowDispatch(JSON.stringify({ ref: "main" }));
            console.log(JSON.stringify({ badCheck, goodCheck }));
            """
        )

        assert result["badCheck"]["status"] == 422
        assert result["badCheck"]["body"]["message"] == 'Unexpected inputs provided: ["adhoc_mode"]'
        assert result["goodCheck"]["status"] == 204
