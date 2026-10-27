"""Unit tests for feedback engine, address normalization, and JSON store persistence."""

import os
import json
import pytest
from src.feedback import (
    normalize_address,
    load_feedback,
    save_feedback,
    record_feedback,
    is_disliked,
    is_shortlisted,
)


class TestFeedbackNormalization:
    """Tests address canonicalization across various Australian road suffixes and formatting."""

    def test_normalize_address_standardizes_suffixes(self):
        cases = [
            ("18 Sovereign Way", "Wantirna South", "18sovereignway_wantirnasouth"),
            ("18 Sovereign WAY", "Wantirna South", "18sovereignway_wantirnasouth"),
            ("25 Stud Road", "Rowville", "25studrd_rowville"),
            ("10 High Street", "Glen Waverley", "10highst_glenwaverley"),
            ("5 Cathies Lane", "Wantirna South", "5cathieslane_wantirnasouth"),
            ("12 Grand Boulevard", "Mount Waverley", "12grandbvd_mountwaverley"),
            ("7 Park Crescent", "Wheelers Hill", "7parkcres_wheelershill"),
            ("32 Outlook Drive", "Lysterfield", "32outlookdr_lysterfield"),
            ("9 Sunny Court", "Burwood East", "9sunnyct_burwoodeast"),
        ]
        for raw_addr, raw_suburb, expected in cases:
            assert normalize_address(raw_addr, raw_suburb) == expected

    def test_normalize_address_strips_punctuation_and_spaces(self):
        assert normalize_address("18/A Sovereign Way, Apt #2", "Wantirna South!") == "18asovereignwayapt2_wantirnasouth"
        assert normalize_address("   100  Springvale   Rd.  ", "  Glen   Waverley  ") == "100springvalerd_glenwaverley"

    def test_normalize_address_empty(self):
        assert normalize_address("") == ""
        assert normalize_address("", "Wantirna South") == ""


class TestFeedbackStorePersistence:
    """Tests atomic JSON file operations, resilience, and error handling."""

    def test_load_feedback_creates_default_when_missing(self, tmp_path):
        store_path = str(tmp_path / "non_existent_feedback.json")
        data = load_feedback(store_path)
        assert data["version"] == "1.0"
        assert "shortlisted" in data
        assert "disliked" in data
        assert isinstance(data["shortlisted"], dict)
        assert isinstance(data["disliked"], dict)

    def test_load_feedback_handles_corrupted_json_gracefully(self, tmp_path):
        corrupt_file = tmp_path / "corrupt_feedback.json"
        corrupt_file.write_text("{ broken json: [", encoding="utf-8")
        data = load_feedback(str(corrupt_file))
        assert data["version"] == "1.0"
        assert data["shortlisted"] == {}
        assert data["disliked"] == {}

    def test_save_feedback_atomic_write(self, tmp_path):
        store_path = str(tmp_path / "store.json")
        data = {
            "version": "1.0",
            "shortlisted": {"18sovereignway_wantirnasouth": {"address": "18 Sovereign Way"}},
            "disliked": {},
        }
        success = save_feedback(data, store_path)
        assert success is True
        assert os.path.exists(store_path)

        with open(store_path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        assert "18sovereignway_wantirnasouth" in loaded["shortlisted"]
        assert loaded["updated_at"] is not None


class TestFeedbackActions:
    """Tests like, dislike, undo, and state transitions."""

    def test_record_like_action(self, tmp_path):
        store_path = str(tmp_path / "test_feedback.json")
        success, msg, store = record_feedback(
            action="like",
            address="18 Sovereign Way",
            suburb="Wantirna South",
            postcode="3152",
            listing_id="prop-001",
            path=store_path,
        )
        assert success is True
        assert "shortlisted successfully" in msg
        assert is_shortlisted("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is True
        assert is_disliked("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is False

    def test_record_dislike_action(self, tmp_path):
        store_path = str(tmp_path / "test_feedback.json")
        success, msg, store = record_feedback(
            action="dislike",
            address="25 Bad Street",
            suburb="Rowville",
            postcode="3178",
            listing_id="prop-002",
            path=store_path,
        )
        assert success is True
        assert "dismissed" in msg
        assert is_disliked("25 Bad Street", "Rowville", "prop-002", path=store_path) is True
        assert is_shortlisted("25 Bad Street", "Rowville", "prop-002", path=store_path) is False

    def test_transition_from_like_to_dislike_removes_from_shortlist(self, tmp_path):
        store_path = str(tmp_path / "test_feedback.json")
        # 1. Like
        record_feedback("like", "18 Sovereign Way", "Wantirna South", "3152", "prop-001", path=store_path)
        assert is_shortlisted("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is True

        # 2. Change to Dislike
        record_feedback("dislike", "18 Sovereign Way", "Wantirna South", "3152", "prop-001", path=store_path)
        assert is_shortlisted("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is False
        assert is_disliked("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is True

    def test_transition_from_dislike_to_like_removes_from_disliked(self, tmp_path):
        store_path = str(tmp_path / "test_feedback.json")
        # 1. Dislike
        record_feedback("dislike", "18 Sovereign Way", "Wantirna South", "3152", "prop-001", path=store_path)
        assert is_disliked("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is True

        # 2. Change to Like
        record_feedback("like", "18 Sovereign Way", "Wantirna South", "3152", "prop-001", path=store_path)
        assert is_disliked("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is False
        assert is_shortlisted("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is True

    def test_undo_action_removes_from_both(self, tmp_path):
        store_path = str(tmp_path / "test_feedback.json")
        record_feedback("like", "18 Sovereign Way", "Wantirna South", "3152", "prop-001", path=store_path)
        assert is_shortlisted("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is True

        record_feedback("undo", "18 Sovereign Way", "Wantirna South", "3152", "prop-001", path=store_path)
        assert is_shortlisted("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is False
        assert is_disliked("18 Sovereign Way", "Wantirna South", "prop-001", path=store_path) is False

    def test_invalid_action_rejected(self, tmp_path):
        store_path = str(tmp_path / "test_feedback.json")
        success, msg, _ = record_feedback("invalid_action", "18 Sovereign Way", path=store_path)
        assert success is False
        assert "Invalid feedback action" in msg

    def test_matching_by_listing_id_fallback(self, tmp_path):
        store_path = str(tmp_path / "test_feedback.json")
        record_feedback("like", "18 Sovereign Way", "Wantirna South", listing_id="unique-id-999", path=store_path)
        # Check matching by ID even if address is slightly different
        assert is_shortlisted("Different Address", "Different Suburb", listing_id="unique-id-999", path=store_path) is True
