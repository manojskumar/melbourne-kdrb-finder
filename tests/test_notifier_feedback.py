"""Unit tests verifying feedback buttons, URLs, and shortlist badges in email cards."""

import re
import urllib.parse
from src.notifier import EmailNotifier
from src.evaluator import PropertyEvaluator


class TestNotifierFeedbackRendering:
    """Verifies that like / dislike action buttons and shortlist badges render correctly in email digests."""

    def test_property_card_includes_like_and_dislike_buttons(self, base_config, sample_raw_house):
        notifier = EmailNotifier(recipient_email="test@user.com", portal_base_url="http://127.0.0.1:8080")
        evaluator = PropertyEvaluator(base_config)
        evaluated = evaluator.evaluate(sample_raw_house)

        card_html = notifier._render_property_card(evaluated)

        # Check for Like button
        assert "👍 Shortlist (Keep in Alerts)" in card_html
        assert "http://127.0.0.1:8080/feedback?action=like" in card_html
        assert f"address={urllib.parse.quote_plus(sample_raw_house.address)}" in card_html
        assert f"suburb={urllib.parse.quote_plus(sample_raw_house.suburb)}" in card_html
        assert f"id={urllib.parse.quote_plus(sample_raw_house.id)}" in card_html

        # Check for Dislike button
        assert "👎 Dislike (Remove from Alerts)" in card_html
        assert "http://127.0.0.1:8080/feedback?action=dislike" in card_html

    def test_property_card_renders_shortlist_badge_when_shortlisted(self, base_config, sample_raw_house):
        notifier = EmailNotifier(recipient_email="test@user.com", portal_base_url="http://127.0.0.1:8080")
        evaluator = PropertyEvaluator(base_config)
        evaluated = evaluator.evaluate(sample_raw_house)

        # Non-shortlisted case
        card_html_normal = notifier._render_property_card(evaluated)
        assert "⭐ SHORTLISTED" not in card_html_normal

        # Shortlisted case
        evaluated.is_shortlisted = True
        card_html_shortlisted = notifier._render_property_card(evaluated)
        assert "⭐ SHORTLISTED" in card_html_shortlisted

    def test_property_card_sanitizes_feedback_button_parameters(self, base_config, sample_raw_house):
        """Ensures special characters in addresses (e.g. quotes, ampersands, slashes) don't break HTML attributes."""
        sample_raw_house.address = "18 & 18A Sovereign 'Way' <script>"
        notifier = EmailNotifier(recipient_email="test@user.com", portal_base_url="http://127.0.0.1:8080")
        evaluator = PropertyEvaluator(base_config)
        evaluated = evaluator.evaluate(sample_raw_house)

        card_html = notifier._render_property_card(evaluated)
        # Should not contain raw unescaped script tag or unquoted ampersands in href
        assert "<script>" not in card_html
        assert "action=like" in card_html
