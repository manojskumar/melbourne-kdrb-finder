"""Unit tests for DomainFetcher and ingestion regex parsing logic."""

import pytest
from unittest.mock import patch, MagicMock
from src.fetcher import DomainFetcher


class TestFetcherNormalization:
    """Tests address parsing, price extraction, and dimensions heuristics."""

    @pytest.mark.parametrize(
        "address_input, expected_num, expected_street",
        [
            ("18 Sovereign Way, Wantirna South VIC 3152", "18", "Sovereign Way"),
            ("8A Cathies Lane, Wantirna South", "8A", "Cathies Lane"),
            ("2/14 Carrington Drive, Lysterfield", "2/14", "Carrington Drive"),
            ("Lot 102 Highvale Road", "Lot 102", "Highvale Road"),
            ("Address in Glen Waverley", None, "Address in Glen Waverley"),
            ("", None, ""),
        ],
    )
    def test_parse_address_components(self, address_input, expected_num, expected_street):
        # Arrange
        fetcher = DomainFetcher()

        # Act
        num, street = fetcher._parse_address_components(address_input)

        # Assert
        assert num == expected_num
        assert street == expected_street

    @pytest.mark.parametrize(
        "price_str, expected_min, expected_max",
        [
            ("$980,000 - $1,050,000", 980000.0, 1050000.0),
            ("$950k - $1.05m", 950000.0, 1050000.0),
            ("$1,100,000", 1100000.0, 1100000.0),
            ("$1.15M", 1150000.0, 1150000.0),
            ("Auction this Saturday", None, None),
            ("Auction Saturday 14th Oct at 11:30am", None, None),
            ("Contact Agent for Guide", None, None),
            ("Expressions of Interest", None, None),
            ("", None, None),
            ("Unparseable text with no numbers", None, None),
        ],
    )
    def test_extract_price_range(self, price_str, expected_min, expected_max):
        # Arrange
        fetcher = DomainFetcher()

        # Act
        p_min, p_max = fetcher._extract_price_range(price_str)

        # Assert
        assert p_min == expected_min
        assert p_max == expected_max

    @pytest.mark.parametrize(
        "desc_text, expected_size",
        [
            ("Huge rectangular block of 765sqm with wide frontage.", 765.0),
            ("Prime 720m2 allotment ready for your dream home.", 720.0),
            ("Approx 850 sqm parcel in prestigious pocket.", 850.0),
            ("Beautiful home with no land size stated.", None),
            ("", None),
        ],
    )
    def test_extract_land_size_from_text(self, desc_text, expected_size):
        # Arrange
        fetcher = DomainFetcher()

        # Act
        size = fetcher._extract_land_size_from_text(desc_text)

        # Assert
        assert size == expected_size

    def test_extract_dimensions_verified_text(self):
        # Arrange: Text explicitly states 17.5m frontage and 42m depth
        fetcher = DomainFetcher()
        text = "Wide 17.5m frontage and 42m depth on a flat regular allotment."

        # Act
        frontage, depth, is_rect, is_est = fetcher._extract_dimensions(text, land_size=735.0)

        # Assert
        assert frontage == 17.5
        assert depth == 42.0
        assert is_rect is True
        assert is_est is False

    def test_extract_dimensions_synthetic_fallback(self):
        # Arrange: Missing dimensions in text, but land size is 720sqm
        fetcher = DomainFetcher()
        text = "Lovely land with no explicit dimensions listed in text."

        # Act
        frontage, depth, is_rect, is_est = fetcher._extract_dimensions(text, land_size=720.0)

        # Assert
        assert frontage is not None
        assert depth is not None
        assert is_rect is True
        assert is_est is True  # Must be explicitly marked as estimated

    def test_irregular_lot_detection(self):
        # Arrange: Text contains irregular or battle-axe keywords
        fetcher = DomainFetcher()
        text = "Private rear battle-axe allotment of 800sqm with long driveway."

        # Act
        _, _, is_rect, _ = fetcher._extract_dimensions(text, land_size=800.0)

        # Assert
        assert is_rect is False

    @pytest.mark.parametrize(
        "text_input, expected_direction",
        [
            ("Exceptional north-facing rectangular allotment in high demand.", "North"),
            ("Stunning home with a northerly aspect and bright backyard.", "North"),
            ("Entrance facing the north with wide street frontage.", "North"),
            ("Stunning home with a northerly rear yard for entertaining.", "North Rear"),
            ("North-facing rear allotment capturing all-day sun.", "North Rear"),
            ("North facing backyard with established fruit trees.", "North Rear"),
            ("Rear yard faces north under ResCode solar requirements.", "North Rear"),
            ("Prime east facing allotment ready for development.", "East"),
            ("Easterly orientation captures morning sun.", "East"),
            ("West-facing rear yard with sunset views.", "West"),
            ("South facing frontage with wide driveway.", "South"),
            ("Standard rectangular property without orientation details.", None),
            ("", None),
        ],
    )
    def test_extract_facing_direction(self, text_input, expected_direction):
        # Arrange
        fetcher = DomainFetcher()

        # Act
        direction = fetcher._extract_facing_direction(text_input)

        # Assert
        assert direction == expected_direction


class TestDomainApiIntegrationMocks:
    """Tests Domain API response parsing and graceful error degradation."""

    @patch("requests.post")
    def test_domain_api_success_200(self, mock_post):
        # Arrange
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {
                "type": "PropertyListing",
                "listing": {
                    "id": 998877,
                    "headline": "Grand French Provincial Site",
                    "summaryDescription": "Flat 780sqm parcel with 18m frontage. Perfect rectangular lot.",
                    "propertyDetails": {
                        "displayableAddress": "10 Harcrest Boulevard, Wantirna South",
                        "propertyType": "House",
                        "landArea": 780.0,
                    },
                    "priceDetails": {
                        "displayPrice": "$990,000 - $1,050,000",
                    },
                    "saleMode": "Buy",
                    "status": "Available",
                    "advertiser": {
                        "name": "Ray White Wantirna",
                    },
                    "media": [
                        {"category": "Image", "url": "https://images.domain.com/sample.jpg"}
                    ],
                    "dateListed": "2026-10-25",
                },
            }
        ]
        mock_post.return_value = mock_response

        fetcher = DomainFetcher(api_key="test-api-key")

        # Act
        listings = fetcher.fetch_suburb_listings(
            suburb="Wantirna South",
            postcode="3152",
            property_types=["house", "land"],
            min_price=500000.0,
            max_price=1100000.0,
            min_land_size=650.0,
        )

        # Assert
        assert len(listings) == 1
        listing = listings[0]
        assert listing.id == "998877"
        assert listing.address == "10 Harcrest Boulevard, Wantirna South"
        assert listing.land_size_sqm == 780.0
        assert listing.price_min == 990000.0
        assert listing.price_max == 1050000.0
        assert listing.agency_name == "Ray White Wantirna"
        assert listing.is_rectangular is True

    @patch("requests.get")
    @patch("requests.post")
    def test_domain_api_and_web_failure_returns_empty_by_default_without_fake_samples(self, mock_post, mock_get):
        # Arrange: Domain API returns HTTP 500 and public web feed is unreachable
        mock_post.return_value = MagicMock(status_code=500, text="Internal Server Error")
        mock_get.return_value = MagicMock(status_code=403, text="Forbidden")

        fetcher = DomainFetcher(api_key="test-api-key")

        # Act: Default production mode (allow_sample_fallback=False)
        listings = fetcher.fetch_suburb_listings(
            suburb="Wantirna South",
            postcode="3152",
            property_types=["house", "land"],
            min_price=500000.0,
            max_price=1100000.0,
            min_land_size=650.0,
        )

        # Assert: Must NOT inject synthetic sample listings in production mode
        assert listings == []

    @patch("requests.get")
    @patch("requests.post")
    def test_domain_api_failure_allows_sample_fallback_only_when_explicit_demo_enabled(self, mock_post, mock_get):
        # Arrange: Explicit --demo / allow_sample_fallback=True mode
        mock_post.return_value = MagicMock(status_code=500, text="Internal Server Error")
        mock_get.return_value = MagicMock(status_code=503, text="Offline")

        fetcher = DomainFetcher(api_key="test-api-key", allow_sample_fallback=True)

        # Act
        listings = fetcher.fetch_suburb_listings(
            suburb="Wantirna South",
            postcode="3152",
            property_types=["house", "land"],
            min_price=500000.0,
            max_price=1100000.0,
            min_land_size=650.0,
        )

        # Assert: Explicit demo mode returns synthetic sample catalog
        assert len(listings) > 0
        assert any("Sovereign Way" in l.address for l in listings)

    def test_domain_api_null_fields_resilience(self):
        # Arrange: Domain JSON with null values across optional fields
        fetcher = DomainFetcher()
        raw_with_nulls = {
            "type": "PropertyListing",
            "listing": {
                "id": 112233,
                "headline": None,
                "summaryDescription": None,
                "description": None,
                "propertyDetails": {
                    "displayableAddress": None,
                    "propertyType": None,
                    "landArea": None,
                },
                "priceDetails": {
                    "displayPrice": None,
                    "priceFrom": None,
                    "priceTo": None,
                },
                "saleMode": None,
                "status": None,
                "advertiser": None,
                "media": None,
            },
        }

        # Act: Normalizing listing with nulls should not raise exceptions
        parsed = fetcher._normalize_domain_listing(raw_with_nulls, suburb="Wantirna South", postcode="3152")

        # Assert: Successfully parsed with safe fallback defaults
        assert parsed is not None
        assert parsed.id == "112233"
        assert parsed.price_display == "Contact Agent"
        assert parsed.price_min is None
        assert parsed.price_max is None
        assert parsed.land_size_sqm is None
        assert parsed.address == "Address in Wantirna South"
        assert parsed.agency_name == "Local Real Estate"

    def test_soi_price_revelation_contact_agent(self):
        # Arrange: Domain JSON with displayPrice "Contact Agent" but structured price range
        fetcher = DomainFetcher()
        raw = {
            "type": "PropertyListing",
            "listing": {
                "id": 445566,
                "headline": "Prime Opportunity",
                "propertyDetails": {
                    "displayableAddress": "25 High Street, Wantirna South",
                    "propertyType": "House",
                    "landArea": 750.0,
                },
                "priceDetails": {
                    "displayPrice": "Contact Agent",
                    "priceFrom": 980000,
                    "priceTo": 1050000,
                },
            },
        }

        # Act
        parsed = fetcher._normalize_domain_listing(raw, suburb="Wantirna South", postcode="3152")

        # Assert: Reveals internal agent SOI guide in price_display
        assert parsed is not None
        assert parsed.price_display == "Contact Agent (Guide: $980,000 - $1,050,000)"
        assert parsed.price_min == 980000.0
        assert parsed.price_max == 1050000.0

    def test_soi_price_revelation_auction_single_price(self):
        # Arrange: Domain JSON with displayPrice "Auction" and single internal price
        fetcher = DomainFetcher()
        raw = {
            "type": "PropertyListing",
            "listing": {
                "id": 778899,
                "headline": "Auction Site",
                "propertyDetails": {
                    "displayableAddress": "12 Ridge Road, Glen Waverley",
                    "propertyType": "Land",
                    "landArea": 700.0,
                },
                "priceDetails": {
                    "displayPrice": "Auction",
                    "price": 1050000,
                },
            },
        }

        # Act
        parsed = fetcher._normalize_domain_listing(raw, suburb="Glen Waverley", postcode="3150")

        # Assert: Reveals internal agent SOI guide for single price point
        assert parsed is not None
        assert parsed.price_display == "Auction (Guide: $1,050,000)"
        assert parsed.price_min == 1050000.0
        assert parsed.price_max == 1050000.0
        assert parsed.sale_method == "Auction"

    @patch("requests.get")
    def test_public_domain_web_feed_next_data_extraction(self, mock_get):
        """Tests live public Domain.com.au __NEXT_DATA__ suburb feed ingestion when DOMAIN_API_KEY is unset."""
        import json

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
                                    "price": "$990,000 - $1,060,000",
                                    "headline": "North-Facing 780sqm Allotment in Harcrest Estate with 18m Frontage",
                                    "address": {
                                        "street": "24 Harcrest Boulevard",
                                        "suburb": "WANTIRNA SOUTH",
                                        "state": "VIC",
                                        "postcode": "3152",
                                    },
                                    "features": {
                                        "propertyType": "house",
                                        "propertyTypeFormatted": "House",
                                        "landSize": 780,
                                        "landUnit": "m²",
                                    },
                                    "tags": {"tagText": "Private Sale"},
                                    "branding": {"agencyName": "Barry Plant Wantirna"},
                                    "images": ["https://bucket-api.domain.com.au/v1/bucket/image/live1.jpg"],
                                },
                            },
                            "201999222": {
                                "id": 201999222,
                                "listingModel": {
                                    "id": 201999222,
                                    "url": "/99-sold-street-wantirna-south-vic-3152-201999222",
                                    "price": "Under Offer",
                                    "address": {
                                        "street": "99 Sold Street",
                                        "suburb": "WANTIRNA SOUTH",
                                        "state": "VIC",
                                        "postcode": "3152",
                                    },
                                    "features": {"propertyType": "house", "landSize": 750},
                                    "tags": {"tagText": "Under Offer"},
                                    "branding": {"agencyName": "Ray White"},
                                },
                            },
                            "201999333": {
                                "id": 201999333,
                                "listingModel": {
                                    "id": 201999333,
                                    "url": "/5-other-suburb-scoresby-vic-3179-201999333",
                                    "price": "$950,000",
                                    "address": {
                                        "street": "5 Other Street",
                                        "suburb": "SCORESBY",
                                        "state": "VIC",
                                        "postcode": "3179",
                                    },
                                    "features": {"propertyType": "house", "landSize": 750},
                                },
                            },
                        }
                    }
                }
            }
        }

        html_body = (
            '<!DOCTYPE html><html><head>'
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data_payload)}</script>'
            "</head><body></body></html>"
        )
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = html_body
        mock_get.return_value = mock_resp

        fetcher = DomainFetcher(api_key=None)
        listings = fetcher.fetch_suburb_listings(
            suburb="Wantirna South",
            postcode="3152",
            property_types=["house", "land"],
            min_price=500000.0,
            max_price=1100000.0,
            min_land_size=650.0,
        )

        # Surrounds ("SCORESBY") must be dropped; 2 Wantirna South listings normalized (1 Available, 1 Under Offer)
        assert len(listings) == 2
        active = next(l for l in listings if l.id == "201999111")
        under_offer = next(l for l in listings if l.id == "201999222")

        assert active.status == "Available"
        assert active.address == "24 Harcrest Boulevard"
        assert active.land_size_sqm == 780.0
        assert active.estimated_frontage == 18.0
        assert active.facing_direction == "North"
        assert active.listing_url == "https://www.domain.com.au/24-harcrest-boulevard-wantirna-south-vic-3152-201999111"
        assert "sample-" not in active.listing_url

        assert under_offer.status == "Under Offer"

    @patch("requests.get")
    def test_public_domain_web_feed_enriches_detail_page_when_search_card_lacks_description(self, mock_get):
        """Verifies that when a search card in listingsMap lacks headline/description, the detail page __NEXT_DATA__ is fetched to extract verified frontage, depth, and orientation."""
        import json

        search_payload = {
            "props": {
                "pageProps": {
                    "componentProps": {
                        "listingsMap": {
                            "201888777": {
                                "id": 201888777,
                                "listingModel": {
                                    "id": 201888777,
                                    "url": "/10-cathies-lane-wantirna-south-vic-3152-201888777",
                                    "price": "$1,020,000",
                                    "address": {
                                        "street": "10 Cathies Lane",
                                        "suburb": "WANTIRNA SOUTH",
                                        "state": "VIC",
                                        "postcode": "3152",
                                    },
                                    "features": {
                                        "propertyType": "house",
                                        "landSize": "760m²",
                                    },
                                    "tags": {"tagText": "Private Sale"},
                                    "branding": {"agencyName": "Ray White Wantirna"},
                                    "images": [{"url": "https://bucket-api.domain.com.au/v1/bucket/image/cathies.jpg"}],
                                },
                            }
                        }
                    }
                }
            }
        }

        detail_payload = {
            "props": {
                "pageProps": {
                    "componentProps": {
                        "headline": "Prime Rectangular KDRB Block in Cathies Lane",
                        "description": [
                            "Set on a flat 760sqm allotment with a wide 19.0m frontage and 40.0m depth.",
                            "Boasting a prized north-facing rear yard ideal for a French Provincial build.",
                        ],
                    }
                }
            }
        }

        search_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(search_payload)}</script></head></html>'
        detail_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(detail_payload)}</script></head></html>'

        mock_get.side_effect = [
            MagicMock(status_code=200, text=search_html),
            MagicMock(status_code=200, text=detail_html),
        ]

        fetcher = DomainFetcher(api_key=None)
        listings = fetcher.fetch_suburb_listings(
            suburb="Wantirna South",
            postcode="3152",
            property_types=["house", "land"],
            min_price=500000.0,
            max_price=1100000.0,
            min_land_size=650.0,
        )

        assert len(listings) == 1
        item = listings[0]
        assert item.title == "Prime Rectangular KDRB Block in Cathies Lane"
        assert item.land_size_sqm == 760.0
        assert item.estimated_frontage == 19.0
        assert item.estimated_depth == 40.0
        assert item.is_frontage_estimated is False
        assert item.facing_direction == "North Rear"
        assert item.photo_url == "https://bucket-api.domain.com.au/v1/bucket/image/cathies.jpg"
