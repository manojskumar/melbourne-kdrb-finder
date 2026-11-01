"""Unit tests for EmailNotifier, Resend API dispatch, XSS mitigation, and alert modes."""

import os
import pytest
from unittest.mock import patch, MagicMock
from src.notifier import EmailNotifier
from src.evaluator import PropertyEvaluator


class TestEmailNotifier:
    """Tests email card formatting, Resend dispatch, and XSS sanitization."""

    @patch("requests.post")
    def test_resend_api_success_dispatch(self, mock_post, base_config, sample_raw_house):
        # Arrange
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        notifier = EmailNotifier(api_key="re_test_key_123", recipient_email="test@user.com")
        evaluator = PropertyEvaluator(base_config)
        prop = evaluator.evaluate(sample_raw_house)

        # Act
        success = notifier.dispatch_alert([prop], alert_mode="listing")

        # Assert
        assert success is True
        assert mock_post.called
        call_args, call_kwargs = mock_post.call_args
        assert call_args[0] == "https://api.resend.com/emails"
        assert call_kwargs["headers"]["Authorization"] == "Bearer re_test_key_123"
        assert call_kwargs["json"]["to"] == ["test@user.com"]
        assert "Wantirna South" in call_kwargs["json"]["subject"]

    @patch("requests.post")
    def test_resend_api_multiple_comma_separated_recipients(self, mock_post, base_config, sample_raw_house):
        # Arrange: Recipient string contains multiple comma-separated emails
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_post.return_value = mock_response

        notifier = EmailNotifier(api_key="re_test_key_123", recipient_email="primary@user.com, partner@user.com ")
        evaluator = PropertyEvaluator(base_config)
        prop = evaluator.evaluate(sample_raw_house)

        # Act
        success = notifier.dispatch_alert([prop], alert_mode="listing")

        # Assert: Correctly split into array of clean email strings
        assert success is True
        call_args, call_kwargs = mock_post.call_args
        assert call_kwargs["json"]["to"] == ["primary@user.com", "partner@user.com"]

    def test_local_preview_fallback_when_no_api_key(self, base_config, sample_raw_house, tmp_path):
        # Arrange: No Resend API key configured
        with patch.dict("os.environ", {"RESEND_API_KEY": ""}, clear=False):
            notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
            evaluator = PropertyEvaluator(base_config)
            prop = evaluator.evaluate(sample_raw_house)

            # Act
            with patch("os.getcwd", return_value=str(tmp_path)):
                success = notifier.dispatch_alert([prop], alert_mode="listing")

            # Assert: Writes local file without crashing
            assert success is True
            assert os.path.exists(os.path.join(str(tmp_path), "last_email_preview.html"))

    def test_alert_mode_silence_zero_properties_skips_dispatch(self):
        # Arrange: alert_mode is 'silence' and 0 matching properties
        notifier = EmailNotifier(api_key="re_test_key_123", recipient_email="test@user.com")

        # Act
        with patch.object(notifier, "_send_email") as mock_send:
            success = notifier.dispatch_alert([], alert_mode="silence")

        # Assert: No email dispatched, returns True
        assert success is True
        mock_send.assert_not_called()

    def test_alert_mode_heartbeat_zero_properties_sends_checkin(self):
        # Arrange: alert_mode is 'heartbeat' and 0 matching properties
        notifier = EmailNotifier(api_key="re_test_key_123", recipient_email="test@user.com")

        # Act
        with patch.object(notifier, "_send_email", return_value=True) as mock_send:
            success = notifier.dispatch_alert([], alert_mode="heartbeat")

        # Assert: Sends 1-line checkin email
        assert success is True
        assert mock_send.called
        subject, html_content = mock_send.call_args[0]
        assert "Heartbeat" in html_content or "0 New Matches Today" in subject

    def test_xss_sanitization_in_property_card(self, base_config, sample_raw_house):
        # Arrange: Malicious script tag injected into listing address and agency
        notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
        evaluator = PropertyEvaluator(base_config)

        sample_raw_house.address = "<script>alert('XSS')</script> 12 Dangerous Way"
        sample_raw_house.agency_name = "Agency <img src=x onerror=alert(1)>"
        sample_raw_house.photo_url = 'https://images.com/pic.jpg" onerror="alert(2)'
        sample_raw_house.listing_url = "javascript:alert(3)"
        prop = evaluator.evaluate(sample_raw_house)

        # Act
        card_html = notifier._render_property_card(prop)

        # Assert: Script tag and unescaped HTML characters MUST be escaped
        assert "<script>" not in card_html
        assert "&lt;script&gt;alert(&#x27;XSS&#x27;)&lt;/script&gt;" in card_html
        assert "<img src=x" not in card_html
        assert "&lt;img src=x onerror=alert(1)&gt;" in card_html
        assert 'onerror="alert(2)' not in card_html
        assert "javascript:alert(3)" not in card_html

    def test_frontage_estimation_badge_rendering(self, base_config, sample_raw_house):
        # Arrange
        notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
        evaluator = PropertyEvaluator(base_config)

        # Act 1: Verified frontage
        sample_raw_house.is_frontage_estimated = False
        prop_verified = evaluator.evaluate(sample_raw_house)
        card_verified = notifier._render_property_card(prop_verified)

        # Act 2: Estimated frontage
        sample_raw_house.is_frontage_estimated = True
        prop_est = evaluator.evaluate(sample_raw_house)
        card_est = notifier._render_property_card(prop_est)

        # Assert
        assert "(Verified)" in card_verified
        assert "(Est.)" in card_est

    def test_facing_direction_rendered_in_card(self, base_config, sample_raw_house):
        # Arrange
        notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
        evaluator = PropertyEvaluator(base_config)

        # Act 1: Explicit facing direction
        sample_raw_house.facing_direction = "North"
        prop = evaluator.evaluate(sample_raw_house)
        card_html = notifier._render_property_card(prop)

        # Assert 1
        assert "Facing" in card_html
        assert "North" in card_html

        # Act 2: Unspecified facing direction
        sample_raw_house.facing_direction = None
        prop_unspecified = evaluator.evaluate(sample_raw_house)
        card_unspecified = notifier._render_property_card(prop_unspecified)

        # Assert 2
        assert "Unspecified" in card_unspecified

    def test_github_actions_fails_fast_when_resend_api_key_missing(self, base_config, sample_raw_house):
        """Regression test: In GitHub Actions (GITHUB_ACTIONS=true), missing RESEND_API_KEY must return False (fail-fast) rather than silently returning True."""
        with patch.dict("os.environ", {"GITHUB_ACTIONS": "true", "RESEND_API_KEY": ""}, clear=False):
            notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
            evaluator = PropertyEvaluator(base_config)
            prop = evaluator.evaluate(sample_raw_house)
            success = notifier.dispatch_alert([prop], alert_mode="listing", is_adhoc_run=True)

        assert success is False
        assert notifier.sent_via_resend is False
        assert "RESEND_API_KEY secret is not configured" in (notifier.last_error or "")

    def test_fails_fast_when_recipient_email_missing_with_api_key(self, base_config, sample_raw_house):
        """Regression test: When RESEND_API_KEY is present but RECIPIENT_EMAIL is blank, dispatch_alert must return False with clear error."""
        with patch.dict("os.environ", {"RECIPIENT_EMAIL": ""}, clear=False):
            notifier = EmailNotifier(api_key="re_valid_key", recipient_email="")
            evaluator = PropertyEvaluator(base_config)
            prop = evaluator.evaluate(sample_raw_house)
            success = notifier.dispatch_alert([prop], alert_mode="listing")

        assert success is False
        assert "RECIPIENT_EMAIL is not configured" in (notifier.last_error or "")

    def test_digest_html_distinguishes_live_vs_sample_feed_banner(self, base_config, sample_raw_house):
        """Verifies the email digest banner explicitly labels Live Market Feed vs Offline Demo Sample Feed."""
        notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
        evaluator = PropertyEvaluator(base_config)

        # 1. Live URL
        sample_raw_house.listing_url = "https://www.domain.com.au/18-sovereign-way-wantirna-south-vic-3152-201999111"
        live_prop = evaluator.evaluate(sample_raw_house)
        live_html = notifier._render_digest_html([live_prop])
        assert "Live Market Feed Active" in live_html

        # 2. Sample URL
        sample_raw_house.listing_url = "https://www.domain.com.au/sample-ws-101"
        sample_prop = evaluator.evaluate(sample_raw_house)
        sample_html = notifier._render_digest_html([sample_prop])
        assert "Offline Demo Sample Feed Active" in sample_html

    def test_email_card_main_heading_and_hero_link_to_realestate_com_au(self, base_config, sample_raw_house):
        """Verifies that the main property title heading, hero image, and REA button use a targeted lookup
        query rather than the broken ?keywords= REA endpoint that renders 'We couldn't find anything that quite matches your search'.
        """
        notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
        evaluator = PropertyEvaluator(base_config)
        prop = evaluator.evaluate(sample_raw_house)

        card_html = notifier._render_property_card(prop)

        # 1. Main address heading right below image is a hyperlink with targeted query avoiding REA 0-result empty search
        assert "18+Sovereign+Way+Wantirna+South+VIC+realestate.com.au" in card_html
        assert "18 Sovereign Way, Wantirna South ↗" in card_html

        # 2. Prominent REA action button is present
        assert "View on Realestate.com.au ↗" in card_html

        # 3. Verified Portal listing URL is preserved in dedicated button
        assert "View Verified Domain Listing ↗" in card_html

    def test_email_card_native_realestate_listing_uses_direct_url(self, base_config, sample_raw_house):
        """When a listing originates directly from realestate.com.au, rea_url uses the direct listing link."""
        notifier = EmailNotifier(api_key=None, recipient_email="test@user.com")
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.listing_url = "https://www.realestate.com.au/property-house-vic-wantirna-south-143500123"
        prop = evaluator.evaluate(sample_raw_house)

        card_html = notifier._render_property_card(prop)

        assert 'href="https://www.realestate.com.au/property-house-vic-wantirna-south-143500123"' in card_html
        assert "View Verified Realestate.com.au Listing ↗" in card_html
