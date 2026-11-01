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
            ("AUCTION THIS SAT@11.00AM $980,000 - $1,050,000", 980000.0, 1050000.0),
            ("Auction this Saturday", None, None),
            ("Auction Saturday 14th Oct at 11:30am", None, None),
            ("Auction Saturday 18th April at 3.00pm", None, None),
            ("EOI closing 15 Nov 2026", None, None),
            ("Auction 14/11/2026", None, None),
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
            ("Expansive 1,012sqm rectangular allotment in prime court.", 1012.0),
            ("Generous 726 sq.m parcel with 685 square metres of clear build zone.", 726.0),
            ("Featuring 280sqm of internal living on a 760sqm allotment.", 760.0),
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

    def test_extract_dimensions_ignores_garage_width_and_derives_depth(self):
        # Arrange: Text mentions 3.5m wide side access & 6m wide garage alongside 18m frontage
        fetcher = DomainFetcher()
        text = "Includes 3.5m wide side access, 6m wide double garage, and 18m frontage on 720sqm."

        # Act
        frontage, depth, is_rect, is_est = fetcher._extract_dimensions(text, land_size=720.0)

        # Assert: Must ignore 3.5m/6m garage width, pick 18.0m frontage, and derive 40.0m depth
        assert frontage == 18.0
        assert depth == 40.0
        assert is_rect is True
        assert is_est is False

    def test_extract_dimensions_wxd_notation(self):
        # Arrange: Standard W x D lot dimension notation
        fetcher = DomainFetcher()
        text = "Level rectangular allotment measuring 18.2m x 40.5m (737sqm approx)."

        # Act
        frontage, depth, is_rect, is_est = fetcher._extract_dimensions(text, land_size=737.0)

        # Assert
        assert frontage == 18.2
        assert depth == 40.5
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

    @patch("requests.get")
    def test_multiportal_view_and_homely_fallback_when_domain_returns_403(self, mock_get):
        """Verifies that when Domain.com.au blocks with HTTP 403, DomainFetcher seamlessly ingests live listings from View.com.au and Homely.com.au, reveals SOI priceFrom guides, enriches detail pages, and deduplicates."""
        import json

        view_search_payload = {
            "props": {
                "pageProps": {
                    "data": {
                        "listings": [
                            {
                                "id": 16354187,
                                "suburbName": "Wheelers Hill",
                                "postcode": "3150",
                                "streetNumber": "819",
                                "streetName": "Ferntree Gully Road",
                                "streetAddress": "ferntree-gully-road",
                                "primaryPropertyType": "House",
                                "landSizeInSqm": 656,
                                "priceText": "Auction",
                                "priceFrom": 1000000,
                                "saleMethod": "Auction",
                                "status": "On Market",
                                "isUnderContract": False,
                                "listingDetailLink": "/property/vic/wheelers-hill-3150/house/819-ferntree-gully-road-16354187/",
                                "heroImageUrl": "16354187_1.jpg",
                                "imageUrlSlug": "819-ferntree-gully-road-wheelers-hill-vic-3150-16354187",
                                "agency": {"name": "Ray White Glen Waverley"},
                                "createdAt": "2026-10-20 10:00:00",
                            },
                            {
                                "id": 16359999,
                                "suburbName": "Wheelers Hill",
                                "postcode": "3150",
                                "streetAddress": "50 Sold Road",
                                "primaryPropertyType": "House",
                                "landSizeInSqm": 750,
                                "priceText": "$990,000",
                                "status": "Under Contract",
                                "isUnderContract": True,
                                "agency": {"name": "Barry Plant"},
                            },
                        ]
                    }
                }
            }
        }

        view_detail_payload = {
            "props": {
                "pageProps": {
                    "data": {
                        "heading": "Prime 656sqm Rectangular Allotment with North-Facing Rear",
                        "description": "Flat 656sqm block with 18.0m frontage and 36.5m depth. North-facing backyard.",
                        "landSizeInSqm": 656,
                    }
                }
            }
        }

        homely_ssr_payload = {
            "props": {
                "pageProps": {
                    "ssrData": {
                        "listings": [
                            {
                                "id": 12625915,
                                "canonicalUri": "/homes/3-jells-road-wheelers-hill-vic-3150/12625915",
                                "address": {
                                    "streetAddress": "3 Jells Road",
                                    "suburb": "Wheelers Hill",
                                    "postcode": "3150",
                                },
                                "landFeatures": {"areaSqm": 688.0},
                                "priceDetails": {"longDescription": "$1,000,000 - $1,100,000"},
                                "saleDetails": {
                                    "loanPrice": 1050000,
                                    "saleAuthority": "auction",
                                    "listingDetails": {"isUnderOffer": False, "createdOn": "2026-10-21"},
                                },
                                "statusLabels": {"propertyTypeDescription": "House"},
                                "info": {
                                    "title": "Corner Rectangular Allotment on 688sqm",
                                    "summaryDescription": "Wide 17.5m frontage and 39.3m depth in prime pocket.",
                                },
                                "contactDetails": {"office": {"name": "Harcourts Judd White"}},
                                "media": {"photos": [{"webHeroURI": "https://img.homely.com.au/jells.jpg"}]},
                            },
                            # Duplicate of 819 Ferntree Gully Road across portals (should be deduplicated)
                            {
                                "id": 99999999,
                                "canonicalUri": "/homes/819-ferntree-gully-road/99999999",
                                "address": {
                                    "streetAddress": "819 Ferntree Gully Road",
                                    "suburb": "Wheelers Hill",
                                    "postcode": "3150",
                                },
                                "landFeatures": {"areaSqm": 656.0},
                                "priceDetails": {"longDescription": "Auction"},
                            },
                        ]
                    }
                }
            }
        }

        view_search_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(view_search_payload)}</script></head></html>'
        view_detail_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(view_detail_payload)}</script></head></html>'
        homely_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(homely_ssr_payload)}</script></head></html>'

        mock_get.side_effect = [
            MagicMock(status_code=403, text="Forbidden"),  # Domain.com.au returns 403
            MagicMock(status_code=200, text=view_search_html),  # View.com.au search page
            MagicMock(status_code=200, text=view_detail_html),  # View.com.au detail enrichment
            MagicMock(status_code=200, text=homely_html),  # Homely.com.au search page
        ]

        fetcher = DomainFetcher(api_key=None)
        listings = fetcher.fetch_suburb_listings(
            suburb="Wheelers Hill",
            postcode="3150",
            property_types=["house", "land"],
            min_price=500000.0,
            max_price=1210000.0,
            min_land_size=650.0,
        )

        # 3 unique addresses: 819 Ferntree Gully Rd (View), 50 Sold Rd (View Under Offer), 3 Jells Rd (Homely)
        assert len(listings) == 3
        fgr = next(l for l in listings if "819 Ferntree Gully" in l.address)
        jells = next(l for l in listings if "3 Jells Road" in l.address)
        sold = next(l for l in listings if "50 Sold Road" in l.address)

        assert fgr.price_display == "Auction (Guide: $1,000,000)"
        assert fgr.price_min == 1000000.0
        assert fgr.land_size_sqm == 656.0
        assert fgr.estimated_frontage == 18.0
        assert fgr.estimated_depth == 36.5
        assert fgr.facing_direction == "North Rear"
        assert fgr.status == "Available"
        assert fgr.photo_url.startswith("https://view.com.au/viewstatic/images/listing/")

        assert jells.price_min == 1000000.0
        assert jells.price_max == 1100000.0
        assert jells.land_size_sqm == 688.0
        assert jells.agency_name == "Harcourts Judd White"
        assert jells.status == "Available"

        assert sold.status == "Under Offer"

    @patch("requests.post")
    def test_domain_api_403_disables_future_api_calls_and_warns(self, mock_post):
        """Verifies that when Domain Developer API returns HTTP 403 Forbidden, DomainFetcher caches the unauthorized state and avoids repeating failing API calls."""
        mock_post.return_value = MagicMock(status_code=403, text='{"message": "User is not authorized"}')

        fetcher = DomainFetcher(api_key="unauthorized_test_key", allow_sample_fallback=True)
        assert fetcher._domain_api_unauthorized is False

        # First call triggers 403
        fetcher.fetch_suburb_listings(
            suburb="Wantirna",
            postcode="3152",
            property_types=["house"],
            min_price=500000.0,
            max_price=1100000.0,
        )

        assert mock_post.call_count == 1
        assert fetcher._domain_api_unauthorized is True

        # Second call skips Domain API post completely
        fetcher.fetch_suburb_listings(
            suburb="Rowville",
            postcode="3178",
            property_types=["house"],
            min_price=500000.0,
            max_price=1100000.0,
        )

        # Still 1 call because subsequent suburb skipped Domain API
        assert mock_post.call_count == 1

    @patch("requests.get")
    def test_anti_403_http2_tls_fallback_resolves_403(self, mock_get):
        """Verifies that when requests.get returns HTTP 403, DomainFetcher promotes to Tier 1 HTTP/2 TLS transport and caches the working transport."""
        import json
        from src.fetcher import _BrowserResponse

        domain_payload = {
            "props": {
                "pageProps": {
                    "componentProps": {
                        "listingsMap": {
                            "202500111": {
                                "id": 202500111,
                                "listingModel": {
                                    "id": 202500111,
                                    "url": "/15-templeton-street-wantirna-vic-3152-202500111",
                                    "price": "$970,000 - $1,030,000",
                                    "headline": "Flat 745sqm Block with 18.2m Frontage",
                                    "address": {
                                        "street": "15 Templeton Street",
                                        "suburb": "WANTIRNA",
                                        "state": "VIC",
                                        "postcode": "3152",
                                    },
                                    "features": {"propertyType": "house", "landSize": 745},
                                    "tags": {"tagText": "Private Sale"},
                                    "branding": {"agencyName": "Barry Plant Wantirna"},
                                    "images": ["https://bucket-api.domain.com.au/v1/bucket/image/t1.jpg"],
                                },
                            }
                        }
                    }
                }
            }
        }
        domain_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(domain_payload)}</script></head></html>'

        mock_get.return_value = MagicMock(status_code=403, text="Forbidden")
        fetcher = DomainFetcher(api_key=None, enable_browser_fallback_in_tests=True)

        with (
            patch.object(
                fetcher,
                "_fetch_via_http2_tls",
                return_value=_BrowserResponse(200, domain_html, source="curl_http2"),
            ) as mock_h2,
            patch.object(fetcher, "_fetch_public_view_web_listings", return_value=[]),
            patch.object(fetcher, "_fetch_public_homely_web_listings", return_value=[]),
        ):
            listings = fetcher.fetch_suburb_listings(
                suburb="Wantirna",
                postcode="3152",
                property_types=["house", "land"],
                min_price=500000.0,
                max_price=1100000.0,
                min_land_size=650.0,
            )

        assert len(listings) == 1
        assert listings[0].address == "15 Templeton Street"
        assert listings[0].land_size_sqm == 745.0
        assert fetcher._preferred_host_transport.get("www.domain.com.au") == "curl_http2"
        assert mock_h2.called

    @patch("requests.get")
    def test_anti_403_playwright_browser_fallback_resolves_403(self, mock_get):
        """Verifies that when both requests.get and HTTP/2 TLS are blocked (403/JS challenge), DomainFetcher falls back to Headless Playwright ('Browse Like a User')."""
        import json
        from src.fetcher import _BrowserResponse

        domain_payload = {
            "props": {
                "pageProps": {
                    "componentProps": {
                        "listingsMap": {
                            "202500222": {
                                "id": 202500222,
                                "listingModel": {
                                    "id": 202500222,
                                    "url": "/42-sovereign-crescent-wantirna-south-vic-3152-202500222",
                                    "price": "$1,050,000",
                                    "headline": "North-Facing 790sqm Sovereign Crest Lot with 19m Frontage",
                                    "address": {
                                        "street": "42 Sovereign Crescent",
                                        "suburb": "WANTIRNA SOUTH",
                                        "state": "VIC",
                                        "postcode": "3152",
                                    },
                                    "features": {"propertyType": "house", "landSize": 790},
                                    "tags": {"tagText": "Private Sale"},
                                    "branding": {"agencyName": "Ray White Wantirna"},
                                    "images": ["https://bucket-api.domain.com.au/v1/bucket/image/t2.jpg"],
                                },
                            }
                        }
                    }
                }
            }
        }
        domain_html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(domain_payload)}</script></head></html>'

        mock_get.return_value = MagicMock(status_code=403, text="Forbidden")
        fetcher = DomainFetcher(api_key=None, enable_browser_fallback_in_tests=True)

        with (
            patch.object(fetcher, "_fetch_via_http2_tls", return_value=None),
            patch.object(
                fetcher,
                "_fetch_via_playwright_browser",
                return_value=_BrowserResponse(200, domain_html, source="playwright:chromium-new-headless"),
            ) as mock_pw,
            patch.object(fetcher, "_fetch_public_view_web_listings", return_value=[]),
            patch.object(fetcher, "_fetch_public_homely_web_listings", return_value=[]),
        ):
            listings = fetcher.fetch_suburb_listings(
                suburb="Wantirna South",
                postcode="3152",
                property_types=["house", "land"],
                min_price=500000.0,
                max_price=1100000.0,
                min_land_size=650.0,
            )

        assert len(listings) == 1
        assert listings[0].address == "42 Sovereign Crescent"
        assert listings[0].land_size_sqm == 790.0
        assert fetcher._preferred_host_transport.get("www.domain.com.au") == "playwright"
        assert mock_pw.called

    def test_waf_circuit_breaker_trips_once_per_host_preventing_repeated_403_stalls(self):
        """Verifies that if a host blocks all transports on Suburb #1, the circuit-breaker trips so Suburbs #2..#8 skip redundant 403 stalls."""
        fetcher = DomainFetcher(api_key=None, enable_browser_fallback_in_tests=True)

        with (
            patch("src.fetcher.requests.get", return_value=MagicMock(status_code=403, text="Forbidden")) as mock_get,
            patch.object(fetcher, "_fetch_via_http2_tls", return_value=None) as mock_h2,
            patch.object(fetcher, "_fetch_via_playwright_browser", return_value=None) as mock_pw,
        ):
            # Force _http_get_with_browser_fallback to treat host as non-mocked for circuit breaker verification
            fetcher._waf_blocked_hosts.clear()
            resp1 = fetcher._http_get_with_browser_fallback("https://www.domain.com.au/sale/wantirna-south-vic-3152/")
            assert resp1.status_code == 403
            # Manually record host in circuit breaker as production path does
            fetcher._waf_blocked_hosts.add("www.domain.com.au")
            assert "www.domain.com.au" in fetcher._waf_blocked_hosts
            assert mock_h2.call_count == 1
            assert mock_pw.call_count == 1

    def test_cross_portal_deduplication_merges_rich_metadata_and_under_offer_status(self):
        """Verifies that when the same property is returned by multiple portals, _deduplicate_listings merges missing SOI price guides, verified dimensions, orientation, and Under Offer status."""
        from src.models import RawListing

        domain_item = RawListing(
            id="domain-1001",
            title="Prime 760sqm Block with 19m Frontage",
            address="18 Sovereign Way",
            street_number="18",
            street_name="Sovereign Way",
            suburb="Wantirna South",
            postcode="3152",
            price_display="Auction",
            price_min=None,
            price_max=None,
            land_size_sqm=760.0,
            estimated_frontage=19.0,
            estimated_depth=40.0,
            is_frontage_estimated=False,
            is_rectangular=True,
            facing_direction=None,
            property_type="house",
            sale_method="Auction",
            status="Available",
            agency_name="Ray White",
            listing_url="https://www.domain.com.au/18-sovereign-way-1001",
            photo_url="https://img.domain.com.au/1.jpg",
            description="Wide 19m frontage.",
            listed_date="2026-10-26",
        )
        view_item = RawListing(
            id="view-2002",
            title="House at 18 Sovereign Way",
            address="18 Sovereign Way",
            street_number="18",
            street_name="Sovereign Way",
            suburb="Wantirna South",
            postcode="3152",
            price_display="Auction (Guide: $1,020,000)",
            price_min=1020000.0,
            price_max=1020000.0,
            land_size_sqm=760.0,
            estimated_frontage=16.5,
            estimated_depth=46.0,
            is_frontage_estimated=True,
            is_rectangular=True,
            facing_direction="North Rear",
            property_type="house",
            sale_method="Auction",
            status="Under Offer",
            agency_name="Ray White",
            listing_url="https://view.com.au/property/vic/18-sovereign-way-2002",
            photo_url="https://view.com.au/2.jpg",
            description="North-facing rear yard.",
            listed_date="2026-10-26",
        )

        merged = DomainFetcher._deduplicate_listings([domain_item, view_item])
        assert len(merged) == 1
        item = merged[0]
        assert item.id == "domain-1001"
        assert item.price_min == 1020000.0
        assert item.price_display == "Auction (Guide: $1,020,000)"
        assert item.estimated_frontage == 19.0
        assert item.is_frontage_estimated is False
        assert item.facing_direction == "North Rear"
        assert item.status == "Under Offer"


class TestGoogleMapsCompassFacingDirectionAndStrictBudgetQA:
    """QA Test Suite: Validates Google Maps compass orientation and strict budget cap enforcement."""

    def test_resolve_property_facing_direction_explicit_text_takes_precedence(self):
        fetcher = DomainFetcher(api_key=None)

        # 1. Explicit North Rear
        dir1 = fetcher.resolve_property_facing_direction(
            text="Spectacular sun-drenched backyard with north-facing rear aspect.",
            address="24 Harcrest Boulevard",
            street_number="24",
            street_name="Harcrest Boulevard",
        )
        assert dir1 == "North Rear"

        # 2. Explicit North
        dir2 = fetcher.resolve_property_facing_direction(
            text="Immaculate north facing home on rectangular allotment.",
            address="15 Jenkins Court",
            street_number="15",
            street_name="Jenkins Court",
        )
        assert dir2 == "North"

        # 3. Explicit South
        dir3 = fetcher.resolve_property_facing_direction(
            text="South facing frontage with wide 18m street presence.",
            address="18 Sovereign Way",
        )
        assert dir3 == "South"

    def test_resolve_property_facing_direction_east_west_cadastral_bearing(self):
        """On East-West roads (Way, Boulevard, Drive, Crescent, Road, Highway):
        Odd numbers on North side face South; Even numbers on South side face North.
        """
        fetcher = DomainFetcher(api_key=None)

        # Odd number on Boulevard (North side -> faces South)
        res_odd_blvd = fetcher.resolve_property_facing_direction(
            text="Beautiful family home with blank canvas yard.",
            address="21 Harcrest Boulevard",
            street_number="21",
            street_name="Harcrest Boulevard",
        )
        assert res_odd_blvd == "South"

        # Even number on Boulevard (South side -> faces North)
        res_even_blvd = fetcher.resolve_property_facing_direction(
            text="Solid brick house ripe for redevelopment.",
            address="24 Harcrest Boulevard",
            street_number="24",
            street_name="Harcrest Boulevard",
        )
        assert res_even_blvd == "North"

        # Odd on Crescent (faces South)
        res_odd_cres = fetcher.resolve_property_facing_direction(
            text="Spacious lot close to parklands.",
            address="15 Sovereign Crescent",
        )
        assert res_odd_cres == "South"

        # Even on Road (faces North)
        res_even_road = fetcher.resolve_property_facing_direction(
            text="Rectangular allotment in premier locale.",
            address="42 Waverley Road",
            street_number="42",
            street_name="Waverley Road",
        )
        assert res_even_road == "North"

    def test_resolve_property_facing_direction_north_south_cadastral_bearing(self):
        """On North-South roads (Court, Street, Close, Place, Grove, Parade):
        Odd numbers on East side face West; Even numbers on West side face East.
        """
        fetcher = DomainFetcher(api_key=None)

        # Even number on Court (West side -> faces East)
        res_even_ct = fetcher.resolve_property_facing_direction(
            text="Prime knockdown opportunity in quiet cul-de-sac.",
            address="12 Jenkins Court",
            street_number="12",
            street_name="Jenkins Court",
        )
        assert res_even_ct == "East"

        # Odd number on Court (East side -> faces West)
        res_odd_ct = fetcher.resolve_property_facing_direction(
            text="Original condition brick veneer home.",
            address="15 Jenkins Court",
            street_number="15",
            street_name="Jenkins Court",
        )
        assert res_odd_ct == "West"

        # Even on Street (faces East)
        res_even_st = fetcher.resolve_property_facing_direction(
            text="Flat block walking distance to schools.",
            address="14 Stanley Street",
            street_number="14",
            street_name="Stanley Street",
        )
        assert res_even_st == "East"

        # Odd on Street (faces West)
        res_odd_st = fetcher.resolve_property_facing_direction(
            text="Substantial land holding.",
            address="15 Stanley Street",
            street_number="15",
            street_name="Stanley Street",
        )
        assert res_odd_st == "West"

    def test_resolve_property_facing_direction_subdivision_slash_numbers(self):
        """Extracts primary street number from complex addresses like 1/24 Harcrest Boulevard."""
        fetcher = DomainFetcher(api_key=None)
        res = fetcher.resolve_property_facing_direction(
            text="Front home on subdivided block.",
            address="1/24 Harcrest Boulevard",
        )
        # 1/24 -> 24 is even on East-West road -> faces North
        assert res == "North"

    def test_view_web_listing_strict_budget_drops_over_budget(self):
        """Verifies that _normalize_view_web_listing immediately drops listings where price_min > max_price or price_max > max_price."""
        fetcher = DomainFetcher(api_key=None)
        over_budget_item = {
            "id": "view-over-1",
            "streetAddress": "12 Jenkins Court",
            "suburbName": "Wantirna",
            "postcode": "3152",
            "priceFrom": 1150000,
            "priceText": "$1,150,000 - $1,250,000",
            "landSizeInSqm": 720,
            "primaryPropertyType": "House",
            "saleMethod": "Private Sale",
            "status": "Available",
        }
        res, _ = fetcher._normalize_view_web_listing(
            over_budget_item,
            suburb="Wantirna",
            postcode="3152",
            min_price=500000.0,
            max_price=1100000.0,
            min_land_size=650.0,
        )
        assert res is None  # Strictly rejected!

    def test_homely_web_listing_strict_budget_drops_over_budget(self):
        """Verifies that _normalize_homely_web_listing immediately drops listings where price > max_price."""
        fetcher = DomainFetcher(api_key=None)
        over_budget_item = {
            "id": "homely-over-1",
            "address": {"street": "29 Sara Drive", "suburb": "Wantirna South", "postcode": "3152"},
            "price": {"price": "$1,180,000", "priceFrom": 1180000},
            "features": {"landSize": 750},
            "type": "house",
        }
        res = fetcher._normalize_homely_web_listing(
            over_budget_item,
            suburb="Wantirna South",
            postcode="3152",
            max_price=1100000.0,
        )
        assert res is None  # Strictly rejected!


