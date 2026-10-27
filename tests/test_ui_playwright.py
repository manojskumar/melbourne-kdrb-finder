"""Playwright UI & Full-Stack Integration Test Suite for Melbourne KDRB Finder.

Executes the headless Chromium Playwright test suite (`playwright_ui_suite.mjs`)
against an isolated workspace and the real `KDRBPortalRequestHandler` + `run_pipeline`
backend (with deterministic mocked property feeds) to verify every UI control,
GitHub API mock roundtrip, hard 650m² clamp, XSS defense, and real end-to-end
Ad-Hoc digest rendering.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.main import run_pipeline
from src.models import RawListing
from src.server import KDRBPortalRequestHandler

PLAYWRIGHT_SUITE_SCRIPT = REPO_ROOT / "tests" / "playwright_ui_suite.mjs"


def _mock_fetch_suburb_listings(
    suburb: str,
    postcode: str,
    property_types: list[str],
    min_price: float = 500000,
    max_price: float = 1100000,
    min_land_size: float = 650,
) -> list[RawListing]:
    """Return deterministic mock RawListing items for full-stack UI -> Server -> Pipeline verification."""
    if suburb == "Wantirna South":
        return [
            RawListing(
                id="domain-mock-101",
                title="24 Sovereign Crescent, Wantirna South VIC 3152",
                address="24 Sovereign Crescent, Wantirna South, VIC 3152",
                street_number="24",
                street_name="Sovereign Crescent",
                suburb="Wantirna South",
                postcode="3152",
                price_display="$980,000 - $1,050,000",
                price_min=980000.0,
                price_max=1050000.0,
                land_size_sqm=740.0,
                estimated_frontage=18.0,
                estimated_depth=41.1,
                is_frontage_estimated=False,
                is_rectangular=True,
                facing_direction="North",
                property_type="house",
                sale_method="Private Sale",
                status="Available",
                agency_name="Ray White Wantirna",
                listing_url="https://www.domain.com.au/24-sovereign-crescent-wantirna-south-vic-3152-2020101010",
                photo_url="https://images.domain.com.au/img/mock101.jpg",
                description="Prime 740sqm level North-facing rectangular allotment in Sovereign Crest ideal for KDRB.",
                listed_date="2026-10-26",
            )
        ]
    if suburb == "Glen Waverley":
        return [
            RawListing(
                id="view-mock-202",
                title="88 Golden Mile Walk, Glen Waverley VIC 3150",
                address="88 Golden Mile Walk, Glen Waverley, VIC 3150",
                street_number="88",
                street_name="Golden Mile Walk",
                suburb="Glen Waverley",
                postcode="3150",
                price_display="$1,080,000",
                price_min=1080000.0,
                price_max=1080000.0,
                land_size_sqm=695.0,
                estimated_frontage=16.8,
                estimated_depth=41.4,
                is_frontage_estimated=False,
                is_rectangular=True,
                facing_direction="North",
                property_type="house",
                sale_method="Private Sale",
                status="Available",
                agency_name="Jellis Craig Monash",
                listing_url="https://www.view.com.au/for-sale/vic/in-glen-waverley-3150/88-golden-mile-walk",
                photo_url="https://images.domain.com.au/img/mock202.jpg",
                description="Spacious 695m2 level block with wide 16.8m frontage in the Golden Mile.",
                listed_date="2026-10-26",
            )
        ]
    return []


def invoke_handler_in_memory(
    workspace_dir: str,
    raw_body: str,
    req_path: str = "/api/run-adhoc",
    req_method: str = "POST",
) -> dict:
    """Invoke KDRBPortalRequestHandler in-memory against the isolated workspace."""
    os.chdir(workspace_dir)
    body_bytes = raw_body.encode("utf-8")
    captured: dict = {"status_code": 500, "body": {}, "html": ""}

    class InMemoryHandler(KDRBPortalRequestHandler):
        def __init__(self):
            self.path = req_path
            self.headers = {
                "Content-Length": str(len(body_bytes)),
                "Content-Type": "application/json",
            }
            self.rfile = io.BytesIO(body_bytes)
            self.wfile = io.BytesIO()

        def _send_json(self, status_code: int, data: dict):
            captured["status_code"] = status_code
            captured["body"] = data

        def _send_html(self, status_code: int, html_content: str):
            captured["status_code"] = status_code
            captured["html"] = html_content

    def stubbed_run_pipeline(**kwargs):
        with (
            patch(
                "src.main.DomainFetcher.fetch_suburb_listings",
                side_effect=_mock_fetch_suburb_listings,
            ),
            patch.dict(
                os.environ,
                {"RESEND_API_KEY": "", "RECIPIENT_EMAIL": "", "GITHUB_ACTIONS": "false"},
                clear=False,
            ),
        ):
            return run_pipeline(**kwargs)

    with patch("src.server.run_pipeline", side_effect=stubbed_run_pipeline):
        handler = InMemoryHandler()
        if req_method.upper() == "GET":
            handler.do_GET()
        else:
            handler.do_POST()

    return captured


@pytest.fixture(scope="module")
def playwright_suite_run(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Execute the headless Chromium Playwright UI suite once and capture all scenario results."""
    if shutil.which("node") is None or not (REPO_ROOT / "node_modules" / "playwright").exists():
        pytest.skip(
            "Playwright UI suite requires Node.js + `npm install` + `npx playwright install chromium`"
        )

    ws = tmp_path_factory.mktemp("kdrb_playwright_ws")
    shutil.copy2(REPO_ROOT / "index.html", ws / "index.html")
    # Use a fixed PRD-default fixture config so UI tests never depend on the user's
    # live, Control-Panel-edited config.json (e.g. their chosen facing direction).
    fixture_cfg = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
    fixture_cfg.update(
        {
            "min_land_size": 650,
            "max_price": 1100000,
            "preferred_facing_direction": "North",
            "property_types": ["house", "land"],
            "alert_mode": "listing",
            "prefer_private_sale": True,
        }
    )
    (ws / "config.json").write_text(json.dumps(fixture_cfg, indent=2), encoding="utf-8")
    (ws / "seen_listings.json").write_text("{}", encoding="utf-8")

    env = os.environ.copy()
    env["KDRB_TEST_BASE_URL"] = "http://127.0.0.1:8080"
    env["KDRB_TEST_WORKSPACE_DIR"] = str(ws)
    env["KDRB_TEST_PYTHON_BIN"] = sys.executable

    proc = subprocess.run(
        ["node", str(PLAYWRIGHT_SUITE_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "workspace": ws,
    }


@pytest.mark.parametrize(
    "scenario_id",
    [
        "test_01_initial_load_and_local_config_autosync",
        "test_02_form_controls_and_650m2_hard_clamp",
        "test_03_save_config_missing_credentials_validation",
        "test_04_save_config_github_api_mock_roundtrip",
        "test_05_fetch_from_repo_populates_ui_controls",
        "test_06_run_adhoc_cloud_and_local_with_mocks",
        "test_07_run_adhoc_graceful_local_fallback_on_github_error",
        "test_08_real_server_adhoc_and_email_preview_dom",
        "test_09_xss_sanitization_in_status_banner",
        "test_10_rendered_digest_links_and_valuation_table_in_browser",
        "test_11_feedback_like_dislike_email_links_and_ui_panels",
    ],
)
def test_playwright_ui_scenario(playwright_suite_run: dict, scenario_id: str) -> None:
    """Verify each Playwright headless Chromium UI integration scenario passes."""
    output = f"STDOUT:\n{playwright_suite_run['stdout']}\nSTDERR:\n{playwright_suite_run['stderr']}"
    assert playwright_suite_run["returncode"] == 0, f"Playwright suite exited non-zero:\n{output}"
    assert f"PASS: {scenario_id}" in playwright_suite_run["stdout"], (
        f"Scenario {scenario_id} did not pass:\n{output}"
    )


def test_playwright_generated_preview_artifact_and_prd_config(playwright_suite_run: dict) -> None:
    """Verify the real backend pipeline generated last_email_preview.html and config.json matches PRD defaults."""
    ws: Path = playwright_suite_run["workspace"]
    preview_file = ws / "last_email_preview.html"
    assert preview_file.exists(), "Expected last_email_preview.html to be generated by Playwright Test 8"
    preview_html = preview_file.read_text(encoding="utf-8")
    assert "24 Sovereign Crescent, Wantirna South" in preview_html
    assert "88 Golden Mile Walk, Glen Waverley" in preview_html
    assert "Playwright UI Suite Summary: 11/11 tests passed." in playwright_suite_run["stdout"]


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--invoke-handler":
        ws_dir = sys.argv[2]
        req_path = sys.argv[3] if len(sys.argv) > 3 else "/api/run-adhoc"
        req_method = sys.argv[4] if len(sys.argv) > 4 else "POST"
        raw_input = sys.stdin.read()
        res = invoke_handler_in_memory(ws_dir, raw_input, req_path=req_path, req_method=req_method)
        print(json.dumps(res))
        sys.exit(0)
