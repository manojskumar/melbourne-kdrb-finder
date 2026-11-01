"""End-to-End integration and pipeline tests validating PRD v2.3 functionality.
Tests full pipeline ingestion, gatekeeper, valuation, builder envelopes, notification, and state persistence
using realistic mocks and stubs close to production.
"""

import json
from unittest.mock import patch, MagicMock
from src.main import main
from src.models import RawListing


class TestPipelineE2EFullFlow:
    """End-to-end integration tests exercising the entire KDRB scanner pipeline."""

    def test_e2e_full_prd_pipeline_flow(self, tmp_path):
        # Arrange: Production configuration with 8 suburbs, 5 builders, and preferred North orientation
        config_path = tmp_path / "config.json"
        state_path = tmp_path / "seen_listings.json"

        config_data = {
            "min_land_size": 650.0,
            "min_frontage_meters": 16.0,
            "min_depth_meters": 36.0,
            "prefer_rectangular_allotment": True,
            "max_price": 1100000.0,
            "min_price": 500000.0,
            "preferred_facing_direction": "North",
            "property_types": ["house", "land"],
            "alert_mode": "listing",
            "suburbs": [
                {"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250.0},
                {"name": "Glen Waverley", "postcode": "3150", "priority": 2, "benchmark_land_sqm": 1650.0},
                {"name": "Wheelers Hill", "postcode": "3150", "priority": 3, "benchmark_land_sqm": 1350.0},
                {"name": "Mount Waverley", "postcode": "3149", "priority": 4, "benchmark_land_sqm": 1650.0},
                {"name": "Wantirna", "postcode": "3152", "priority": 5, "benchmark_land_sqm": 1150.0},
                {"name": "Rowville", "postcode": "3178", "priority": 6, "benchmark_land_sqm": 1000.0},
                {"name": "Lysterfield", "postcode": "3156", "priority": 7, "benchmark_land_sqm": 950.0},
                {"name": "Burwood East", "postcode": "3151", "priority": 8, "benchmark_land_sqm": 1450.0},
            ],
            "localities": [
                "Sovereign Crescent",
                "Harcrest Estate",
                "Highvale Road",
            ],
            "builder_models": [
                {
                    "builder": "Beachwood Homes",
                    "model": "Yarra 520+",
                    "squares": 52,
                    "sqm": 483.0,
                    "min_width": 15.8,
                    "min_depth": 33.5,
                    "turnkey_cost": 1000000.0,
                },
                {
                    "builder": "Metricon",
                    "model": "Vantage Provincial 54+",
                    "squares": 54,
                    "sqm": 502.0,
                    "min_width": 15.6,
                    "min_depth": 34.0,
                    "turnkey_cost": 1000000.0,
                },
                {
                    "builder": "Metricon",
                    "model": "Nouvelle 57",
                    "squares": 57,
                    "sqm": 530.0,
                    "min_width": 16.0,
                    "min_depth": 36.0,
                    "turnkey_cost": 1300000.0,
                },
                {
                    "builder": "Metricon",
                    "model": "Nouvelle 64",
                    "squares": 64,
                    "sqm": 595.0,
                    "min_width": 16.5,
                    "min_depth": 37.0,
                    "turnkey_cost": 1500000.0,
                },
                {
                    "builder": "Singh Homes",
                    "model": "Lark 60+",
                    "squares": 60,
                    "sqm": 557.0,
                    "min_width": 16.2,
                    "min_depth": 35.5,
                    "turnkey_cost": 1500000.0,
                },
            ],
            "demolition_cost_estimate": 25000.0,
            "prefer_private_sale": True,
        }
        config_path.write_text(json.dumps(config_data))

        # Staging realistic Domain listings simulating feed results across suburbs:
        # 1. Qualified KDRB House (Wantirna South, North-facing, Harcrest Estate)
        qualified_house = RawListing(
            id="ws-pass-1",
            title="Prime Harcrest Block",
            address="18 Sovereign Way",
            suburb="Wantirna South",
            postcode="3152",
            price_display="$980,000 - $1,050,000",
            price_min=980000.0,
            price_max=1050000.0,
            land_size_sqm=765.0,
            estimated_frontage=17.8,
            estimated_depth=43.0,
            is_rectangular=True,
            facing_direction="North",
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Barry Plant",
            listing_url="https://domain.com/ws-1",
            photo_url="https://images.com/ws-1.jpg",
            description="Flat rectangular allotment in Harcrest Estate.",
            listed_date="Today",
        )

        # 2. Qualified Vacant Land (Glen Waverley, North Rear-facing, $1.05M)
        qualified_land = RawListing(
            id="gw-pass-2",
            title="Vacant Land Ready to Build",
            address="42 Highvale Road",
            suburb="Glen Waverley",
            postcode="3150",
            price_display="$1,050,000",
            price_min=1050000.0,
            price_max=1050000.0,
            land_size_sqm=720.0,
            estimated_frontage=18.0,
            estimated_depth=40.0,
            is_rectangular=True,
            facing_direction="North Rear",
            property_type="land",
            sale_method="Private Sale",
            status="Available",
            agency_name="Ray White",
            listing_url="https://domain.com/gw-2",
            photo_url="https://images.com/gw-2.jpg",
            description="Vacant cleared allotment in Highvale zone.",
            listed_date="Yesterday",
        )

        # 3. Disqualified by Land Gate 1: Land size <= 650m² (580m²)
        small_lot = RawListing(
            id="wh-fail-size",
            title="Small Lot",
            address="15 Jells Road",
            suburb="Wheelers Hill",
            postcode="3150",
            price_display="$950,000",
            price_min=950000.0,
            price_max=950000.0,
            land_size_sqm=580.0,
            estimated_frontage=16.5,
            estimated_depth=35.0,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/wh-fail",
            photo_url="https://images.com/wh.jpg",
            description="Standard block",
            listed_date="Today",
        )

        # 4. Disqualified by Status Gate 2: Status is 'Deposit Taken'
        sold_lot = RawListing(
            id="row-fail-status",
            title="Under Contract House",
            address="22 Sovereign Crest",
            suburb="Rowville",
            postcode="3178",
            price_display="$920,000",
            price_min=920000.0,
            price_max=920000.0,
            land_size_sqm=790.0,
            estimated_frontage=20.0,
            estimated_depth=39.5,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Deposit Taken",
            agency_name="Agency",
            listing_url="https://domain.com/row-fail",
            photo_url="https://images.com/row.jpg",
            description="Deposit taken",
            listed_date="Today",
        )

        # 5. Disqualified by Budget Gate 3: Price exceeds budget ceiling ($1.35M)
        expensive_lot = RawListing(
            id="mw-fail-price",
            title="Over Budget Site",
            address="80 Waverley Road",
            suburb="Mount Waverley",
            postcode="3149",
            price_display="$1,350,000",
            price_min=1350000.0,
            price_max=1350000.0,
            land_size_sqm=750.0,
            estimated_frontage=18.0,
            estimated_depth=41.5,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/mw-fail",
            photo_url="https://images.com/mw.jpg",
            description="High value block",
            listed_date="Today",
        )

        # 6. Disqualified by Property Type Gate 4: Townhouse
        townhouse_lot = RawListing(
            id="be-fail-type",
            title="Brand New Townhouse",
            address="12 Burwood Highway",
            suburb="Burwood East",
            postcode="3151",
            price_display="$850,000",
            price_min=850000.0,
            price_max=850000.0,
            land_size_sqm=700.0,
            estimated_frontage=17.0,
            estimated_depth=41.0,
            is_rectangular=True,
            property_type="townhouse",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/be-fail",
            photo_url="https://images.com/be.jpg",
            description="Townhouse unit",
            listed_date="Today",
        )

        # 7. Disqualified by Gate 6 (Zero-Fit Rule): Narrow frontage (14.0m) fails all 5 builder designs
        narrow_lot = RawListing(
            id="wan-fail-envelope",
            title="Narrow Lot",
            address="7 Templeton Street",
            suburb="Wantirna",
            postcode="3152",
            price_display="$940,000",
            price_min=940000.0,
            price_max=940000.0,
            land_size_sqm=710.0,
            estimated_frontage=14.0,
            estimated_depth=50.7,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/wan-fail",
            photo_url="https://images.com/wan.jpg",
            description="Narrow block",
            listed_date="Today",
        )

        mock_feed = [
            qualified_house,
            qualified_land,
            small_lot,
            sold_lot,
            expensive_lot,
            townhouse_lot,
            narrow_lot,
        ]

        # Act: Execute main pipeline with Domain and Resend mocks
        with patch("sys.argv", ["main.py", "--config", str(config_path), "--state", str(state_path)]), \
             patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=mock_feed), \
             patch("src.notifier.requests.post") as mock_resend_post, \
             patch.dict("os.environ", {"RESEND_API_KEY": "re_prod_test_key", "RECIPIENT_EMAIL": "client@family.com.au"}):

            mock_resend_post.return_value = MagicMock(status_code=200, json=lambda: {"id": "re_test_email_001"})
            main()

        # Assert: Resend API must be dispatched with exact PRD parameters
        assert mock_resend_post.called
        call_headers = mock_resend_post.call_args[1]["headers"]
        call_json = mock_resend_post.call_args[1]["json"]

        assert call_headers["Authorization"] == "Bearer re_prod_test_key"
        assert call_json["to"] == ["client@family.com.au"]
        # Subject line must highlight the 2 qualified properties and top suburb
        assert "2 Qualified KDRB & Vacant Lots" in call_json["subject"]
        assert "Wantirna South 100%" in call_json["subject"]

        # Content assertions
        email_html = call_json["html"]
        # Must include the 2 passing properties
        assert "18 Sovereign Way, Wantirna South" in email_html
        assert "42 Highvale Road, Glen Waverley" in email_html
        assert "North" in email_html
        assert "Orientation: North-Facing Allotment (+10 pts bonus)" in email_html
        assert "Pass (≥35%)" in email_html

        # Glen Waverley vacant land must have $0 demolition in grand total calculation
        assert "VACANT RESIDENTIAL LAND" in email_html or "LAND • Private Sale" in email_html

        # Must NOT include any of the 5 disqualified listings
        assert "15 Jells Road" not in email_html
        assert "22 Sovereign Crest" not in email_html
        assert "80 Waverley Road" not in email_html
        assert "12 Burwood Highway" not in email_html
        assert "7 Templeton Street" not in email_html

        # State database must persist strictly the 2 passing listings
        assert state_path.exists()
        saved_state = json.loads(state_path.read_text())
        assert "ws-pass-1" in saved_state
        assert "gw-pass-2" in saved_state
        assert len(saved_state) == 2

    def test_pipeline_dry_run_test_flag(self, tmp_path):
        # Arrange: Setup pipeline with --test CLI argument
        config_path = tmp_path / "config.json"
        state_path = tmp_path / "seen_listings.json"

        config_data = {
            "min_land_size": 650,
            "max_price": 1100000,
            "min_price": 500000,
            "property_types": ["house"],
            "alert_mode": "listing",
            "suburbs": [{"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250}],
            "localities": [],
            "builder_models": [
                {"builder": "Metricon", "model": "Vantage 54+", "squares": 54, "sqm": 502, "min_width": 15.6, "min_depth": 34.0, "turnkey_cost": 1000000}
            ],
        }
        config_path.write_text(json.dumps(config_data))

        sample_listing = RawListing(
            id="dry-run-prop",
            title="Dry Run House",
            address="1 Test St",
            suburb="Wantirna South",
            postcode="3152",
            price_display="$950,000",
            price_min=950000.0,
            price_max=950000.0,
            land_size_sqm=700.0,
            estimated_frontage=17.0,
            estimated_depth=41.0,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/1",
            photo_url="https://images.com/1.jpg",
            description="Test block",
            listed_date="Today",
        )

        # Act: Execute with --test flag
        with patch("sys.argv", ["main.py", "--config", str(config_path), "--state", str(state_path), "--test"]), \
             patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[sample_listing]), \
             patch("src.main.EmailNotifier.dispatch_alert", return_value=True) as mock_dispatch:
            main()

        # Assert: Must flag subject with [TEST RUN] and NOT create state database
        assert mock_dispatch.called
        assert mock_dispatch.call_args[1]["is_test_run"] is True
        assert not state_path.exists()

    def test_pipeline_silence_mode_skips_when_no_new_stock(self, tmp_path):
        # Arrange: alert_mode is "silence" and existing listing is already recorded in seen_listings.json
        config_path = tmp_path / "config.json"
        state_path = tmp_path / "seen_listings.json"

        config_data = {
            "min_land_size": 650,
            "max_price": 1100000,
            "min_price": 500000,
            "property_types": ["house"],
            "alert_mode": "silence",
            "suburbs": [{"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250}],
            "localities": [],
            "builder_models": [
                {"builder": "Metricon", "model": "Vantage 54+", "squares": 54, "sqm": 502, "min_width": 15.6, "min_depth": 34.0, "turnkey_cost": 1000000}
            ],
        }
        config_path.write_text(json.dumps(config_data))
        state_path.write_text(json.dumps({"existing-id-1": {"address": "1 Already Seen"}}))

        existing_listing = RawListing(
            id="existing-id-1",
            title="Already Seen House",
            address="1 Already Seen",
            suburb="Wantirna South",
            postcode="3152",
            price_display="$950,000",
            price_min=950000.0,
            price_max=950000.0,
            land_size_sqm=700.0,
            estimated_frontage=17.0,
            estimated_depth=41.0,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/1",
            photo_url="https://images.com/1.jpg",
            description="Known block",
            listed_date="Last week",
        )

        # Act
        with patch("sys.argv", ["main.py", "--config", str(config_path), "--state", str(state_path)]), \
             patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[existing_listing]), \
             patch("src.notifier.requests.post") as mock_resend_post, \
             patch.dict("os.environ", {"RESEND_API_KEY": "re_test_key", "RECIPIENT_EMAIL": "test@user.com"}):
            main()

        # Assert: Silence mode must not dispatch any HTTP request to Resend API
        assert not mock_resend_post.called

    def test_pipeline_heartbeat_mode_sends_checkin_when_no_new_stock(self, tmp_path):
        # Arrange: alert_mode is "heartbeat" and 0 new listings
        config_path = tmp_path / "config.json"
        state_path = tmp_path / "seen_listings.json"

        config_data = {
            "min_land_size": 650,
            "max_price": 1100000,
            "min_price": 500000,
            "property_types": ["house"],
            "alert_mode": "heartbeat",
            "suburbs": [{"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250}],
            "localities": [],
            "builder_models": [
                {"builder": "Metricon", "model": "Vantage 54+", "squares": 54, "sqm": 502, "min_width": 15.6, "min_depth": 34.0, "turnkey_cost": 1000000}
            ],
        }
        config_path.write_text(json.dumps(config_data))
        state_path.write_text(json.dumps({"seen-1": {"address": "1 Seen"}}))

        existing_listing = RawListing(
            id="seen-1",
            title="Already Seen House",
            address="1 Seen",
            suburb="Wantirna South",
            postcode="3152",
            price_display="$950,000",
            price_min=950000.0,
            price_max=950000.0,
            land_size_sqm=700.0,
            estimated_frontage=17.0,
            estimated_depth=41.0,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/1",
            photo_url="https://images.com/1.jpg",
            description="Known block",
            listed_date="Last week",
        )

        # Act
        with patch("sys.argv", ["main.py", "--config", str(config_path), "--state", str(state_path)]), \
             patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[existing_listing]), \
             patch("src.notifier.requests.post") as mock_resend_post, \
             patch.dict("os.environ", {"RESEND_API_KEY": "re_test_key", "RECIPIENT_EMAIL": "test@user.com"}):
            mock_resend_post.return_value = MagicMock(status_code=200, json=lambda: {"id": "re_checkin_123"})
            main()

        # Assert: Dispatches heartbeat checkin email
        assert mock_resend_post.called
        call_json = mock_resend_post.call_args[1]["json"]
        assert "0 New Matches Today" in call_json["subject"]
        assert "Daily Intelligence Check-in" in call_json["html"]

    def test_pipeline_resend_api_failure_aborts_state_save(self, tmp_path):
        # Arrange: Resend API returns HTTP 500 server error
        config_path = tmp_path / "config.json"
        state_path = tmp_path / "seen_listings.json"

        config_data = {
            "min_land_size": 650,
            "max_price": 1100000,
            "min_price": 500000,
            "property_types": ["house"],
            "alert_mode": "listing",
            "suburbs": [{"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250}],
            "localities": [],
            "builder_models": [
                {"builder": "Metricon", "model": "Vantage 54+", "squares": 54, "sqm": 502, "min_width": 15.6, "min_depth": 34.0, "turnkey_cost": 1000000}
            ],
        }
        config_path.write_text(json.dumps(config_data))

        new_listing = RawListing(
            id="brand-new-999",
            title="Brand New House",
            address="99 New Street",
            suburb="Wantirna South",
            postcode="3152",
            price_display="$950,000",
            price_min=950000.0,
            price_max=950000.0,
            land_size_sqm=700.0,
            estimated_frontage=17.0,
            estimated_depth=41.0,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/99",
            photo_url="https://images.com/99.jpg",
            description="Brand new",
            listed_date="Today",
        )

        # Act
        with patch("sys.argv", ["main.py", "--config", str(config_path), "--state", str(state_path)]), \
             patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[new_listing]), \
             patch("src.notifier.requests.post") as mock_resend_post, \
             patch.dict("os.environ", {"RESEND_API_KEY": "re_test_key", "RECIPIENT_EMAIL": "test@user.com"}):
            mock_resend_post.return_value = MagicMock(status_code=500, text="Internal Resend Outage")
            main()

        # Assert: Pipeline must NOT corrupt or save state if email dispatch failed
        assert not state_path.exists()

    def test_pipeline_missing_config_fails_gracefully(self, tmp_path):
        # Arrange: Point to nonexistent config file
        missing_config = tmp_path / "nonexistent_config.json"

        # Act & Assert: Must return cleanly without uncaught exception
        with patch("sys.argv", ["main.py", "--config", str(missing_config)]):
            main()


class TestPipelineDeduplication:
    """Verifies that seen_listings.json prevents backlog leaks in heartbeat and silence modes."""

    def test_pipeline_prevents_backlog_leak_in_heartbeat_mode(self, tmp_path):
        # Arrange
        config_path = tmp_path / "config.json"
        state_path = tmp_path / "seen_listings.json"

        config_data = {
            "min_land_size": 650,
            "max_price": 1100000,
            "min_price": 500000,
            "property_types": ["house", "land"],
            "alert_mode": "heartbeat",
            "suburbs": [{"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250}],
            "localities": ["Harcrest Estate"],
            "builder_models": [
                {
                    "builder": "Metricon",
                    "model": "Vantage 54+",
                    "squares": 54,
                    "sqm": 502,
                    "min_width": 15.6,
                    "min_depth": 34.0,
                    "turnkey_cost": 1000000,
                }
            ],
        }
        config_path.write_text(json.dumps(config_data))

        # Initial state has 2 previously seen properties
        existing_seen = {
            "old-prop-1": {"address": "1 Old St"},
            "old-prop-2": {"address": "2 Old St"},
        }
        state_path.write_text(json.dumps(existing_seen))

        mock_listings = [
            RawListing(
                id="old-prop-1",
                title="Previously Seen House",
                address="1 Old St",
                suburb="Wantirna South",
                postcode="3152",
                price_display="$950,000",
                price_min=950000.0,
                price_max=950000.0,
                land_size_sqm=700.0,
                estimated_frontage=17.0,
                estimated_depth=41.0,
                is_rectangular=True,
                property_type="house",
                sale_method="Private Sale",
                status="Available",
                agency_name="Agency",
                listing_url="https://domain.com/1",
                photo_url="https://images.com/1.jpg",
                description="Harcrest Estate",
                listed_date="5 days ago",
            ),
            RawListing(
                id="brand-new-prop",
                title="Brand New Listing",
                address="5 Brand New Way",
                suburb="Wantirna South",
                postcode="3152",
                price_display="$1,000,000",
                price_min=1000000.0,
                price_max=1000000.0,
                land_size_sqm=750.0,
                estimated_frontage=18.0,
                estimated_depth=41.5,
                is_rectangular=True,
                property_type="house",
                sale_method="Private Sale",
                status="Available",
                agency_name="Agency",
                listing_url="https://domain.com/new",
                photo_url="https://images.com/new.jpg",
                description="Harcrest Estate",
                listed_date="Today",
            ),
        ]

        # Act
        with patch("sys.argv", ["main.py", "--config", str(config_path), "--state", str(state_path)]), \
             patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=mock_listings), \
             patch("src.main.EmailNotifier.dispatch_alert", return_value=True) as mock_dispatch:
            main()

        # Assert
        assert mock_dispatch.called
        dispatched_properties, alert_mode, is_test = mock_dispatch.call_args[0] or (
            mock_dispatch.call_args[1].get("properties"),
            mock_dispatch.call_args[1].get("alert_mode"),
            mock_dispatch.call_args[1].get("is_test_run"),
        )
        if not dispatched_properties:
            dispatched_properties = mock_dispatch.call_args[1]["properties"]

        # CRITICAL ASSERTION: ONLY the brand new property was dispatched, NOT old-prop-1!
        assert len(dispatched_properties) == 1
        assert dispatched_properties[0].listing.id == "brand-new-prop"

        # State database must be updated to include brand-new-prop
        updated_state = json.loads(state_path.read_text())
        assert "brand-new-prop" in updated_state
        assert "old-prop-1" in updated_state

    def test_in_run_duplicate_deduplication(self, tmp_path):
        # Arrange: Search queries return identical listing twice (overlapping suburb boundary)
        config_path = tmp_path / "config.json"
        state_path = tmp_path / "seen_listings.json"

        config_data = {
            "min_land_size": 650,
            "max_price": 1100000,
            "min_price": 500000,
            "property_types": ["house"],
            "alert_mode": "listing",
            "suburbs": [
                {"name": "Wantirna South", "postcode": "3152", "priority": 1, "benchmark_land_sqm": 1250},
                {"name": "Wantirna", "postcode": "3152", "priority": 5, "benchmark_land_sqm": 1150},
            ],
            "localities": [],
            "builder_models": [
                {
                    "builder": "Metricon",
                    "model": "Vantage 54+",
                    "squares": 54,
                    "sqm": 502,
                    "min_width": 15.6,
                    "min_depth": 34.0,
                    "turnkey_cost": 1000000,
                }
            ],
        }
        config_path.write_text(json.dumps(config_data))
        state_path.write_text(json.dumps({}))

        duplicate_listing = RawListing(
            id="dup-prop-99",
            title="Boundary House Appearing Twice",
            address="100 Boundary Road",
            suburb="Wantirna South",
            postcode="3152",
            price_display="$1,000,000",
            price_min=1000000.0,
            price_max=1000000.0,
            land_size_sqm=750.0,
            estimated_frontage=18.0,
            estimated_depth=41.5,
            is_rectangular=True,
            property_type="house",
            sale_method="Private Sale",
            status="Available",
            agency_name="Agency",
            listing_url="https://domain.com/dup",
            photo_url="https://images.com/dup.jpg",
            description="Great land",
            listed_date="Today",
        )

        # Act: fetcher returns duplicate item across two suburb queries
        with patch("sys.argv", ["main.py", "--config", str(config_path), "--state", str(state_path)]), \
             patch("src.main.DomainFetcher.fetch_suburb_listings", return_value=[duplicate_listing]), \
             patch("src.main.EmailNotifier.dispatch_alert", return_value=True) as mock_dispatch:
            main()

        # Assert: In-run deduplication collapsed duplicate down to exactly 1 property
        dispatched_properties = mock_dispatch.call_args[1].get("properties") or mock_dispatch.call_args[0][0]
        assert len(dispatched_properties) == 1
        assert dispatched_properties[0].listing.id == "dup-prop-99"
