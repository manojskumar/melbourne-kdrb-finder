"""Unit and integration tests for local portal HTTP feedback endpoints and HTML confirmation."""

import io
import json
import urllib.parse
from unittest.mock import patch, MagicMock
from src.server import KDRBPortalRequestHandler
from src.feedback import load_feedback, record_feedback


class TestPortalFeedbackEndpoints:
    """Tests GET /feedback, GET /api/feedback, and POST /api/feedback."""

    def _simulate_get(self, path: str):
        handler = KDRBPortalRequestHandler.__new__(KDRBPortalRequestHandler)
        handler.path = path
        handler.headers = {}
        handler.rfile = io.BytesIO()
        handler.wfile = io.BytesIO()
        handler.status = 200
        handler.response_headers = {}

        def mock_send_response(code):
            handler.status = code

        def mock_send_header(k, v):
            handler.response_headers[k] = v

        handler.send_response = mock_send_response
        handler.send_header = mock_send_header
        handler.end_headers = lambda: None

        handler.do_GET()
        body = handler.wfile.getvalue().decode("utf-8")
        return handler.status, body

    def _simulate_post(self, path: str, json_payload: dict):
        body_bytes = json.dumps(json_payload).encode("utf-8")
        handler = KDRBPortalRequestHandler.__new__(KDRBPortalRequestHandler)
        handler.path = path
        handler.headers = {
            "Content-Length": str(len(body_bytes)),
            "Content-Type": "application/json",
        }
        handler.rfile = io.BytesIO(body_bytes)
        handler.wfile = io.BytesIO()
        handler.status = 200
        handler.response_headers = {}

        def mock_send_response(code):
            handler.status = code

        def mock_send_header(k, v):
            handler.response_headers[k] = v

        handler.send_response = mock_send_response
        handler.send_header = mock_send_header
        handler.end_headers = lambda: None

        handler.do_POST()
        resp_body = handler.wfile.getvalue().decode("utf-8")
        return handler.status, resp_body

    def test_get_feedback_like_action_renders_html_and_saves(self, tmp_path):
        feedback_file = str(tmp_path / "test_feedback.json")
        with patch("src.server.record_feedback", side_effect=lambda **kwargs: record_feedback(**{**kwargs, "path": feedback_file})):
            url = "/feedback?action=like&address=18%20Sovereign%20Way&suburb=Wantirna%20South&id=prop-001"
            status, body = self._simulate_get(url)

            assert status == 200
            assert "Property Shortlisted!" in body
            assert "18 Sovereign Way" in body
            assert "Wantirna South" in body
            assert "Switch to Dislike" in body
            assert "Undo Choice" in body

            # Verify saved in JSON store
            store = load_feedback(feedback_file)
            assert "18sovereignway_wantirnasouth" in store["shortlisted"]

    def test_get_feedback_dislike_action_renders_html_and_saves(self, tmp_path):
        feedback_file = str(tmp_path / "test_feedback.json")
        with patch("src.server.record_feedback", side_effect=lambda **kwargs: record_feedback(**{**kwargs, "path": feedback_file})):
            url = "/feedback?action=dislike&address=25%20Bad%20Street&suburb=Rowville&id=prop-002"
            status, body = self._simulate_get(url)

            assert status == 200
            assert "Property Dismissed!" in body
            assert "25 Bad Street" in body
            assert "Rowville" in body
            assert "Switch to Shortlist" in body

            store = load_feedback(feedback_file)
            assert "25badst_rowville" in store["disliked"]

    def test_get_feedback_undo_action(self, tmp_path):
        feedback_file = str(tmp_path / "test_feedback.json")
        # Pre-seed shortlist
        record_feedback("like", "18 Sovereign Way", "Wantirna South", listing_id="prop-001", path=feedback_file)

        with patch("src.server.record_feedback", side_effect=lambda **kwargs: record_feedback(**{**kwargs, "path": feedback_file})):
            url = "/feedback?action=undo&address=18%20Sovereign%20Way&suburb=Wantirna%20South&id=prop-001"
            status, body = self._simulate_get(url)

            assert status == 200
            assert "Preferences Reset" in body

            store = load_feedback(feedback_file)
            assert "18sovereignway_wantirnasouth" not in store["shortlisted"]

    def test_get_feedback_invalid_action_returns_400(self):
        url = "/feedback?action=unknown_action&address=18%20Sovereign%20Way"
        status, body = self._simulate_get(url)
        assert status == 400
        assert "Feedback Action Error" in body

    def test_get_api_feedback_returns_json(self, tmp_path):
        feedback_file = str(tmp_path / "test_feedback.json")
        record_feedback("like", "18 Sovereign Way", "Wantirna South", listing_id="prop-001", path=feedback_file)

        with patch("src.server.load_feedback", side_effect=lambda *args: load_feedback(feedback_file)):
            status, body = self._simulate_get("/api/feedback")
            assert status == 200
            data = json.loads(body)
            assert data["status"] == "success"
            assert "shortlisted" in data["data"]
            assert "18sovereignway_wantirnasouth" in data["data"]["shortlisted"]

    def test_post_api_feedback_updates_store(self, tmp_path):
        feedback_file = str(tmp_path / "test_feedback.json")
        with patch("src.server.record_feedback", side_effect=lambda **kwargs: record_feedback(**{**kwargs, "path": feedback_file})):
            payload = {
                "action": "like",
                "address": "12 Grand Boulevard",
                "suburb": "Mount Waverley",
                "id": "prop-012",
            }
            status, body = self._simulate_post("/api/feedback", payload)
            assert status == 200
            data = json.loads(body)
            assert data["status"] == "success"
            assert "shortlisted" in data["data"]
            assert "12grandbvd_mountwaverley" in data["data"]["shortlisted"]
