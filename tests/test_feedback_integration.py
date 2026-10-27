"""Integration tests validating feedback influence on evaluator and alert pipeline."""

import os
import json
import pytest
from unittest.mock import patch
from src.models import RawListing
from src.evaluator import PropertyEvaluator
from src.main import run_pipeline
from src.feedback import record_feedback, save_feedback


class TestFeedbackEvaluatorIntegration:
    """Verifies that PropertyEvaluator respects shortlist and dislike stores."""

    def test_disliked_property_fails_gate(self, base_config, sample_raw_house, tmp_path):
        feedback_path = str(tmp_path / "feedback.json")
        record_feedback("dislike", sample_raw_house.address, sample_raw_house.suburb, listing_id=sample_raw_house.id, path=feedback_path)

        evaluator = PropertyEvaluator(base_config, feedback_path=feedback_path)
        evaluated = evaluator.evaluate(sample_raw_house)

        assert evaluated.passes_gate is False
        assert evaluated.is_disliked is True
        assert any("Disliked by user" in reason for reason in evaluated.gate_failure_reasons)

    def test_shortlisted_property_marked_and_scored(self, base_config, sample_raw_house, tmp_path):
        feedback_path = str(tmp_path / "feedback.json")
        record_feedback("like", sample_raw_house.address, sample_raw_house.suburb, listing_id=sample_raw_house.id, path=feedback_path)

        evaluator = PropertyEvaluator(base_config, feedback_path=feedback_path)
        evaluated = evaluator.evaluate(sample_raw_house)

        assert evaluated.passes_gate is True
        assert evaluated.is_shortlisted is True
        assert evaluated.is_disliked is False
        assert any("User Shortlist" in flag for flag in evaluated.flags)


class TestFeedbackPipelineIntegration:
    """Verifies ongoing alert inclusion for shortlisted properties and suppression for disliked ones."""

    def test_shortlisted_property_bypasses_seen_suppression_in_silence_mode(self, base_config, sample_raw_house, tmp_path):
        config_path = str(tmp_path / "config.json")
        state_path = str(tmp_path / "seen.json")
        feedback_path = str(tmp_path / "feedback.json")

        base_config["alert_mode"] = "silence"
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(base_config, f)

        # Mark property as already seen
        seen_db = {sample_raw_house.id: {"first_seen": "2026-10-26T00:00:00Z", "address": sample_raw_house.address}}
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(seen_db, f)

        # Mark property as shortlisted (Liked)
        record_feedback("like", sample_raw_house.address, sample_raw_house.suburb, listing_id=sample_raw_house.id, path=feedback_path)

        with patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[sample_raw_house]), \
             patch("src.main.EmailNotifier.dispatch_alert") as mock_dispatch:
            mock_dispatch.return_value = True

            result = run_pipeline(
                config_path=config_path,
                state_path=state_path,
                feedback_path=feedback_path,
                is_test=True,
                is_adhoc=False,
            )

            assert result["status"] == "success"
            # Ensure mock_dispatch was called with the shortlisted property in dispatch list!
            assert mock_dispatch.called
            dispatched_props = mock_dispatch.call_args[1]["properties"]
            assert len(dispatched_props) == 1
            assert dispatched_props[0].listing.id == sample_raw_house.id
            assert dispatched_props[0].is_shortlisted is True

    def test_disliked_property_is_excluded_from_email_alerts(self, base_config, sample_raw_house, tmp_path):
        config_path = str(tmp_path / "config.json")
        state_path = str(tmp_path / "seen.json")
        feedback_path = str(tmp_path / "feedback.json")

        base_config["alert_mode"] = "listing"
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(base_config, f)

        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({}, f)

        # Mark property as Disliked
        record_feedback("dislike", sample_raw_house.address, sample_raw_house.suburb, listing_id=sample_raw_house.id, path=feedback_path)

        with patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[sample_raw_house]), \
             patch("src.main.EmailNotifier.dispatch_alert") as mock_dispatch:
            mock_dispatch.return_value = True

            result = run_pipeline(
                config_path=config_path,
                state_path=state_path,
                feedback_path=feedback_path,
                is_test=True,
                is_adhoc=False,
            )

            assert result["status"] == "success"
            # Since the only property was disliked, 0 qualified properties should be dispatched
            assert result["qualified_count"] == 0
            assert mock_dispatch.called
            dispatched_props = mock_dispatch.call_args[1]["properties"]
            assert len(dispatched_props) == 0
