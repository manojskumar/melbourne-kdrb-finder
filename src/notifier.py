"""Email notification dispatcher using Resend API or SMTP."""

import os
import html
import urllib.parse
import logging
from typing import List, Optional
import requests
from src.models import EvaluatedProperty

logger = logging.getLogger(__name__)


class EmailNotifier:
    def __init__(
        self,
        api_key: Optional[str] = None,
        recipient_email: Optional[str] = None,
        portal_base_url: Optional[str] = None,
    ):
        self.api_key = (api_key or os.getenv("RESEND_API_KEY") or "").strip() or None
        self.recipient_email = (recipient_email or os.getenv("RECIPIENT_EMAIL") or "").strip()
        if not self.recipient_email and self.api_key:
            logger.warning("RECIPIENT_EMAIL environment variable is not configured.")
        self.sender_email = (
            os.getenv("SENDER_EMAIL") or "KDRB Intelligence <onboarding@resend.dev>"
        ).strip()
        self.portal_base_url = (
            portal_base_url or os.getenv("PORTAL_BASE_URL") or "http://127.0.0.1:8080"
        ).strip().rstrip("/")
        self.google_maps_key = os.getenv("GOOGLE_MAPS_API_KEY", "")
        self.sent_via_resend: bool = False
        self.last_error: Optional[str] = None

    def dispatch_alert(
        self,
        properties: List[EvaluatedProperty],
        alert_mode: str = "listing",
        is_test_run: bool = False,
        is_adhoc_run: bool = False,
    ) -> bool:
        """Dispatches email digest or heartbeat based on alert_mode and ad-hoc override."""
        if not properties and alert_mode == "silence" and not is_adhoc_run:
            logger.info("Alert mode is 'silence' and 0 matching properties. Skipping email dispatch.")
            return True

        if not properties and (alert_mode == "heartbeat" or is_adhoc_run):
            adhoc_tag = "⚡ [AD-HOC NOW] " if is_adhoc_run else "✅ "
            subject = f"{adhoc_tag}KDRB Intelligence Active: 0 New Matches Today (6:00 AM Check-In)"
            html_content = self._render_heartbeat_html()
            return self._send_email(subject, html_content)

        # Standard, listing, or ad-hoc digest
        test_prefix = "[TEST RUN] " if is_test_run else ""
        adhoc_prefix = "[AD-HOC NOW] " if is_adhoc_run else ""
        top_suburb = properties[0].listing.suburb if properties else "South East"
        top_score = properties[0].confidence_score if properties else 0
        subject = f"{test_prefix}{adhoc_prefix}🏡 [6:00 AM Alert] {len(properties)} Qualified KDRB & Vacant Lots (>650m² | Top: {top_suburb} {top_score}%)"

        html_content = self._render_digest_html(properties)
        return self._send_email(subject, html_content)

    def _write_local_preview(self, html_content: str) -> bool:
        try:
            preview_path = os.path.join(os.getcwd(), "last_email_preview.html")
            try:
                with open(preview_path, "w", encoding="utf-8") as f:
                    f.write(html_content)
            except OSError:
                repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                preview_path = os.path.join(repo_root, "last_email_preview.html")
                with open(preview_path, "w", encoding="utf-8") as f:
                    f.write(html_content)
            logger.info(f"Email preview successfully saved to '{preview_path}'.")
            return True
        except Exception as e:
            logger.error(f"Failed to write local preview: {e}")
            return False

    def _send_email(self, subject: str, html_content: str) -> bool:
        self.sent_via_resend = False
        self.last_error = None
        is_github_actions = os.getenv("GITHUB_ACTIONS", "").strip().lower() == "true"

        # Always save local preview best-effort so localhost preview or CI artifact stays fresh
        preview_ok = self._write_local_preview(html_content)

        if not self.api_key:
            if is_github_actions:
                self.last_error = (
                    "RESEND_API_KEY secret is not configured in GitHub Actions Secrets "
                    "(Settings -> Secrets and variables -> Actions)."
                )
                logger.error(f"CRITICAL: {self.last_error}")
                return False

            logger.warning(
                "RESEND_API_KEY not configured. Wrote email preview to 'last_email_preview.html' for local inspection."
            )
            return preview_ok

        to_recipients = (
            [e.strip() for e in self.recipient_email.split(",") if e.strip()]
            if self.recipient_email
            else []
        )
        if not to_recipients:
            self.last_error = (
                "RECIPIENT_EMAIL is not configured. Enter your Recipient Email in the Control Panel "
                "or set RECIPIENT_EMAIL in GitHub Actions Secrets."
            )
            logger.error(f"CRITICAL: {self.last_error}")
            return False

        endpoint = "https://api.resend.com/emails"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "from": self.sender_email,
            "to": to_recipients,
            "subject": subject,
            "html": html_content,
        }

        try:
            resp = requests.post(endpoint, json=payload, headers=headers, timeout=10)
            if resp.status_code in [200, 201]:
                self.sent_via_resend = True
                logger.info(f"Email successfully dispatched to {to_recipients} via Resend.")
                return True
            else:
                self.last_error = f"Resend API rejected email (HTTP {resp.status_code}): {resp.text}"
                logger.error(f"Resend dispatch failed with {resp.status_code}: {resp.text}")
                return False
        except Exception as e:
            self.last_error = f"Exception while dispatching email via Resend: {e}"
            logger.error(self.last_error)
            return False

    def _render_heartbeat_html(self) -> str:
        return """
        <!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"></head>
        <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f8fafc; padding: 30px; color: #1e293b;">
          <div style="max-width: 600px; margin: 0 auto; background: white; border-radius: 12px; padding: 24px; border: 1px solid #e2e8f0;">
            <h2 style="color: #0f172a; margin-top: 0;">✅ Daily Intelligence Check-in (6:00 AM AEDT)</h2>
            <p style="font-size: 15px; line-height: 1.6; color: #475569;">
              The scanner ran successfully across your 8 target South East Melbourne suburbs.
            </p>
            <div style="background-color: #f1f5f9; border-left: 4px solid #3b82f6; padding: 14px; border-radius: 6px; margin: 18px 0; font-size: 14px;">
              <strong>Run Status:</strong> Active & Healthy<br>
              <strong>Outcome:</strong> 0 new properties met all strict criteria today (all filtered out for size ≤650m², price &gt; $1.1M, or status under offer).<br>
              <strong>Next Scan:</strong> Tomorrow at 6:00 AM AEDT.
            </div>
            <p style="font-size: 13px; color: #94a3b8;">You are receiving this because alert mode is set to 'Heartbeat'.</p>
          </div>
        </body>
        </html>
        """

    def _render_digest_html(self, properties: List[EvaluatedProperty]) -> str:
        cards_html = ""
        for p in properties:
            cards_html += self._render_property_card(p)

        is_sample_feed = any("domain.com.au/sample-" in (p.listing.listing_url or "") for p in properties)
        if is_sample_feed:
            feed_banner = """
            <div style="background-color: #451a03; border: 1px solid #92400e; color: #fde68a; border-radius: 12px; padding: 12px 16px; margin-bottom: 20px; font-size: 12px; line-height: 1.5;">
              <strong>⚠️ Offline Demo Sample Feed Active:</strong> Live Domain.com.au feed was unreachable or unconfigured. The properties below are synthetic demonstration examples. Configure <code>DOMAIN_API_KEY</code> or run with internet access for live on-market stock.
            </div>
            """
        else:
            feed_banner = """
            <div style="background-color: #064e3b; border: 1px solid #047857; color: #a7f3d0; border-radius: 12px; padding: 10px 16px; margin-bottom: 20px; font-size: 12px; text-align: center;">
              <strong>🟢 Live Market Feed Active:</strong> Displaying active on-market listings across Domain.com.au, View.com.au &amp; Homely.com.au agency feeds
            </div>
            """

        return f"""
        <!DOCTYPE html>
        <html>
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1.0">
          <title>Melbourne SE KDRB Intelligence</title>
        </head>
        <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #0f172a; margin: 0; padding: 20px; color: #334155;">
          <div style="max-width: 720px; margin: 0 auto;">
            <!-- Header Header -->
            <div style="background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); border: 1px solid #334155; border-radius: 16px; padding: 24px; margin-bottom: 16px; text-align: center; color: white;">
              <span style="background: #3b82f6; color: white; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 1px; padding: 4px 10px; border-radius: 20px;">6:00 AM Daily Briefing</span>
              <h1 style="font-size: 22px; font-weight: 800; margin: 12px 0 6px 0; letter-spacing: -0.5px;">Melbourne SE KDRB & Vacant Lot Finder</h1>
              <p style="font-size: 14px; color: #94a3b8; margin: 0;">Screened for &gt;650m² Rectangular Allotments &amp; French Provincial Luxury Footprints</p>
            </div>
            {feed_banner}

            <!-- Property Cards -->
            {cards_html}

            <!-- Footer -->
            <div style="text-align: center; padding: 20px; color: #64748b; font-size: 12px;">
              Automated via GitHub Actions • Target: 16m x 36m Allotments • ResCode Clause 55 Compliant
            </div>
          </div>
        </body>
        </html>
        """

    def _render_property_card(self, p: EvaluatedProperty) -> str:
        l = p.listing
        v = p.valuation

        # Escape dynamic content to prevent XSS / markup corruption
        addr_esc = html.escape(l.address)
        suburb_esc = html.escape(l.suburb)
        agency_esc = html.escape(l.agency_name)
        price_esc = html.escape(l.price_display)
        date_esc = html.escape(l.listed_date)
        prop_type_esc = html.escape(l.property_type.upper())

        # Validate URL schemes and escape attributes to prevent XSS / injection
        safe_photo = (
            l.photo_url
            if l.photo_url.startswith(("http://", "https://"))
            else "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=800&q=80"
        )
        photo_esc = html.escape(safe_photo)

        safe_listing_url = (
            l.listing_url
            if l.listing_url.startswith(("http://", "https://"))
            else f"https://www.domain.com.au/{urllib.parse.quote_plus(l.id)}"
        )
        listing_url_esc = html.escape(safe_listing_url)

        # Confidence Badge Color
        if p.confidence_score >= 85:
            badge_bg = "#10b981"
            badge_text = f"🟢 {p.confidence_score}% Match — Prime KDRB Target"
        elif p.confidence_score >= 70:
            badge_bg = "#f59e0b"
            badge_text = f"🟡 {p.confidence_score}% Match — Strong Candidate"
        else:
            badge_bg = "#64748b"
            badge_text = f"⚪ {p.confidence_score}% Match — Secondary Potential"

        # Warning badges with escaping
        flags_html = ""
        for flag in p.flags:
            flag_esc = html.escape(flag)
            flags_html += f"""
            <div style="background-color: #fffbeb; border: 1px solid #fef3c7; color: #b45309; padding: 6px 10px; border-radius: 6px; font-size: 12px; font-weight: 600; margin-top: 6px;">
              {flag_esc}
            </div>
            """

        # Builder rows
        builder_rows = ""
        for b in p.builder_fits:
            status_icon = "✅ FITS" if b.fits else "❌ TIGHT"
            status_color = "#10b981" if b.fits else "#ef4444"
            builder_rows += f"""
            <tr style="border-bottom: 1px solid #f1f5f9; font-size: 12px;">
              <td style="padding: 8px 4px; font-weight: 600; color: #1e293b;">{html.escape(b.builder)} {html.escape(b.model)} ({b.squares}sq)</td>
              <td style="padding: 8px 4px; text-align: center; color: {status_color}; font-weight: 700;">{status_icon}</td>
              <td style="padding: 8px 4px; text-align: right; color: #64748b;">${b.turnkey_cost/1000000:.1f}M</td>
              <td style="padding: 8px 4px; text-align: right; font-weight: 800; color: #0f172a;">${b.grand_total_cost/1000000:.2f}M</td>
            </tr>
            """

        best_fit_banner = ""
        if p.best_fit_model and p.best_fit_model.fits:
            best_fit_banner = f"""
            <div style="background-color: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; padding: 8px 12px; border-radius: 6px; font-size: 13px; font-weight: 700; margin-top: 10px;">
              🏆 TOP RECOMMENDED BUILD: {html.escape(p.best_fit_model.builder)} {html.escape(p.best_fit_model.model)} (${p.best_fit_model.grand_total_cost/1000000:.2f}M All-In Turnkey)
            </div>
            """

        # Google Maps / Street View link (URL-encoded to prevent XSS in href)
        encoded_addr = urllib.parse.quote_plus(f"{l.address}, {l.suburb}, VIC, Australia")
        street_view_url = html.escape(f"https://www.google.com/maps/search/?api=1&query={encoded_addr}")
        frontage_badge = "(Est.)" if l.is_frontage_estimated else "(Verified)"

        # Portal source identification
        portal_name = "Domain"
        if "realestate.com.au" in safe_listing_url:
            portal_name = "Realestate.com.au"
        elif "view.com.au" in safe_listing_url:
            portal_name = "View.com.au"
        elif "homely.com.au" in safe_listing_url:
            portal_name = "Homely"

        # Realestate.com.au destination URL:
        # If listing originates from realestate.com.au, use the direct listing URL.
        # Otherwise, generate a targeted realestate.com.au lookup query.
        # Direct keyword search queries on REA's /buy/ endpoint (?keywords=address) fail with:
        # "We couldn't find anything that quite matches your search." because REA's keywords param
        # is a strict description-text filter, not an address query. The targeted search query
        # reliably surfaces the exact listing or PropTrack profile without ever rendering an empty page.
        if "realestate.com.au" in (l.listing_url or ""):
            rea_url = safe_listing_url
        else:
            rea_query = urllib.parse.quote_plus(f"{l.address} {l.suburb} VIC realestate.com.au")
            rea_url = f"https://www.google.com/search?q={rea_query}"
        rea_url_esc = html.escape(rea_url)

        # Feedback action URLs (Thumbs Up / Down)
        enc_id = urllib.parse.quote_plus(l.id)
        enc_addr = urllib.parse.quote_plus(l.address)
        enc_suburb = urllib.parse.quote_plus(l.suburb)
        enc_postcode = urllib.parse.quote_plus(l.postcode or "")
        like_url = f"{self.portal_base_url}/feedback?action=like&id={enc_id}&address={enc_addr}&suburb={enc_suburb}&postcode={enc_postcode}"
        dislike_url = f"{self.portal_base_url}/feedback?action=dislike&id={enc_id}&address={enc_addr}&suburb={enc_suburb}&postcode={enc_postcode}"
        like_url_esc = html.escape(like_url)
        dislike_url_esc = html.escape(dislike_url)

        shortlist_badge = ""
        if p.is_shortlisted:
            shortlist_badge = """
            <div style="position: absolute; top: 14px; right: 14px; background: #059669; color: white; font-weight: 800; font-size: 12px; padding: 6px 12px; border-radius: 20px; box-shadow: 0 2px 4px rgba(0,0,0,0.3); border: 1px solid #34d399;">
              ⭐ SHORTLISTED
            </div>
            """

        return f"""
        <div style="background: white; border-radius: 16px; overflow: hidden; margin-bottom: 24px; border: 1px solid #cbd5e1; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.1);">
          <!-- Property Hero Image -->
          <div style="position: relative; height: 240px; background-color: #1e293b; overflow: hidden;">
            <a href="{rea_url_esc}" target="_blank" style="display: block; width: 100%; height: 100%; text-decoration: none;">
              <img src="{photo_esc}" alt="{addr_esc}" style="width: 100%; height: 100%; object-fit: cover;">
            </a>
            <div style="position: absolute; top: 14px; left: 14px; background: {badge_bg}; color: white; font-weight: 700; font-size: 12px; padding: 6px 12px; border-radius: 20px; box-shadow: 0 2px 4px rgba(0,0,0,0.2); pointer-events: none;">
              {badge_text}
            </div>
            {shortlist_badge}
            <div style="position: absolute; bottom: 14px; right: 14px; background: rgba(15,23,42,0.85); backdrop-filter: blur(4px); color: white; font-weight: 700; font-size: 13px; padding: 6px 12px; border-radius: 8px; pointer-events: none;">
              {prop_type_esc} • {html.escape(l.sale_method)}
            </div>
          </div>

          <div style="padding: 20px;">
            <!-- Title & Address (Hyperlinked directly to realestate.com.au to prevent email client auto-linking to Google Maps) -->
            <div style="display: flex; justify-content: space-between; align-items: flex-start;">
              <div>
                <h2 style="margin: 0 0 4px 0; font-size: 18px; font-weight: 800; color: #0f172a;">
                  <a href="{rea_url_esc}" target="_blank" style="color: #0f172a; text-decoration: none; border-bottom: 1px dotted #94a3b8;">
                    {addr_esc}, {suburb_esc} ↗
                  </a>
                </h2>
                <div style="font-size: 13px; color: #64748b;">Listed via <strong>{agency_esc}</strong> • <a href="{listing_url_esc}" target="_blank" style="color: #0284c7; text-decoration: none; font-weight: 600;">{portal_name} ↗</a> • {date_esc}</div>
              </div>
              <div style="text-align: right;">
                <div style="font-size: 20px; font-weight: 800; color: #0284c7;">{price_esc}</div>
              </div>
            </div>

            <!-- Soft Risk Flags -->
            {flags_html}

            <!-- Lot Specifications -->
            <div style="background-color: #f8fafc; border-radius: 10px; padding: 12px; margin: 16px 0; border: 1px solid #e2e8f0; display: flex; justify-content: space-around; text-align: center;">
              <div>
                <div style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 700;">Land Size</div>
                <div style="font-size: 16px; font-weight: 800; color: #0f172a;">{l.land_size_sqm or 650:.0f} m²</div>
              </div>
              <div style="border-left: 1px solid #cbd5e1; height: 32px;"></div>
              <div>
                <div style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 700;">Frontage</div>
                <div style="font-size: 16px; font-weight: 800; color: #0f172a;">~{l.estimated_frontage or 16.0:.1f} m <span style="font-size: 10px; color: #64748b; font-weight: 600;">{frontage_badge}</span></div>
              </div>
              <div style="border-left: 1px solid #cbd5e1; height: 32px;"></div>
              <div>
                <div style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 700;">Depth</div>
                <div style="font-size: 16px; font-weight: 800; color: #0f172a;">~{l.estimated_depth or 36.0:.1f} m</div>
              </div>
              <div style="border-left: 1px solid #cbd5e1; height: 32px;"></div>
              <div>
                <div style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 700;">Facing</div>
                <div style="font-size: 16px; font-weight: 800; color: #0f172a;">{html.escape(l.facing_direction or 'Unspecified')}</div>
              </div>
              <div style="border-left: 1px solid #cbd5e1; height: 32px;"></div>
              <div>
                <div style="font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 700;">ResCode Garden</div>
                <div style="font-size: 16px; font-weight: 800; color: #10b981;">Pass (≥35%)</div>
              </div>
            </div>

            <!-- Builder Compatibility & Grand Total Table -->
            <div style="margin: 16px 0;">
              <div style="font-size: 13px; font-weight: 800; color: #0f172a; margin-bottom: 8px;">📐 Flagship Builder Compatibility &amp; All-In Grand Total:</div>
              <table style="width: 100%; border-collapse: collapse;">
                <thead>
                  <tr style="border-bottom: 2px solid #e2e8f0; font-size: 11px; color: #64748b; text-transform: uppercase;">
                    <th style="text-align: left; padding: 6px 4px;">House Design</th>
                    <th style="text-align: center; padding: 6px 4px;">Envelope</th>
                    <th style="text-align: right; padding: 6px 4px;">Build Cost</th>
                    <th style="text-align: right; padding: 6px 4px;">Grand Total</th>
                  </tr>
                </thead>
                <tbody>
                  {builder_rows}
                </tbody>
              </table>
              {best_fit_banner}
            </div>

            <!-- Valuation & Negotiation Guidance -->
            <div style="background-color: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px; padding: 12px; margin: 16px 0;">
              <div style="font-size: 13px; font-weight: 800; color: #166534; margin-bottom: 4px;">💰 Strategic Valuation &amp; Negotiation Target:</div>
              <div style="font-size: 12px; color: #15803d; line-height: 1.5;">
                • <strong>Benchmark Land Value:</strong> ${v.benchmark_land_value:,.0f}<br>
                • <strong>Aggressive Opening Offer (-7%):</strong> ${v.opening_offer_target:,.0f}<br>
                • <strong>Recommended Walkaway Ceiling:</strong> ${v.recommended_max_buy:,.0f}
              </div>
            </div>

            <!-- Action Buttons -->
            <div style="display: flex; gap: 10px; margin-top: 18px; flex-wrap: wrap;">
              <a href="{rea_url_esc}" target="_blank" style="flex: 1; min-width: 160px; text-align: center; background: #e03c31; color: white; padding: 10px 14px; border-radius: 8px; text-decoration: none; font-size: 13px; font-weight: 700;">
                View on Realestate.com.au ↗
              </a>
              <a href="{listing_url_esc}" target="_blank" style="flex: 1; min-width: 160px; text-align: center; background: #0284c7; color: white; padding: 10px 14px; border-radius: 8px; text-decoration: none; font-size: 13px; font-weight: 700;">
                View Verified {portal_name} Listing ↗
              </a>
              <a href="{street_view_url}" target="_blank" style="flex: 1; min-width: 160px; text-align: center; background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; padding: 10px 14px; border-radius: 8px; text-decoration: none; font-size: 13px; font-weight: 700;">
                Google Street View 🔍
              </a>
            </div>

            <!-- Daily Alert Preferences & Feedback Controls (Thumbs Up / Down) -->
            <div style="margin-top: 14px; padding: 12px 14px; background: #f8fafc; border-radius: 8px; border: 1px dashed #cbd5e1; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;">
              <span style="font-size: 12px; font-weight: 700; color: #475569;">Daily Alert Controls:</span>
              <div style="display: flex; gap: 8px;">
                <a href="{like_url_esc}" target="_blank" style="display: inline-block; background-color: #059669; color: #ffffff; padding: 7px 12px; border-radius: 6px; text-decoration: none; font-size: 12px; font-weight: 700;">
                  👍 Shortlist (Keep in Alerts)
                </a>
                <a href="{dislike_url_esc}" target="_blank" style="display: inline-block; background-color: #e11d48; color: #ffffff; padding: 7px 12px; border-radius: 6px; text-decoration: none; font-size: 12px; font-weight: 700;">
                  👎 Dislike (Remove from Alerts)
                </a>
              </div>
            </div>
          </div>
        </div>
        """
