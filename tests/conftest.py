"""Pytest fixtures and configuration for KDRB Property Finder test suite."""

import os
import pytest
from src.models import RawListing


@pytest.fixture(autouse=True)
def isolate_ci_environment(monkeypatch):
    """Isolates the test suite from CI runner environment variables.
    Prevents ambient GITHUB_ACTIONS=true from leaking into tests that expect local behavior,
    while allowing tests specifically targeting CI to explicitly patch it.
    """
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


@pytest.fixture
def base_config():
    """Provides a realistic production configuration dictionary."""
    return {
        "min_land_size": 650.0,
        "min_frontage_meters": 16.0,
        "min_depth_meters": 36.0,
        "prefer_rectangular_allotment": True,
        "max_price": 1100000.0,
        "min_price": 500000.0,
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
            "Sovereign Crest",
            "Harcrest Estate",
            "Cathies Lane",
            "Templeton Primary",
            "Golden Mile",
            "Jells Park",
            "Carrington Estate",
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


@pytest.fixture
def sample_raw_house():
    """Provides a baseline valid KDRB house listing."""
    return RawListing(
        id="prop-001",
        title="Original 1970s Brick Home on Flat Rectangular Allotment",
        address="18 Sovereign Way",
        street_number="18",
        street_name="Sovereign Way",
        suburb="Wantirna South",
        postcode="3152",
        price_display="$980,000 - $1,050,000",
        price_min=980000.0,
        price_max=1050000.0,
        land_size_sqm=760.0,
        estimated_frontage=17.5,
        estimated_depth=43.4,
        is_frontage_estimated=False,
        is_rectangular=True,
        property_type="house",
        sale_method="Private Sale",
        status="Available",
        agency_name="Barry Plant Wantirna",
        listing_url="https://www.domain.com.au/sample-prop-001",
        photo_url="https://images.unsplash.com/sample-photo.jpg",
        description="Exceptional knockdown opportunity in the coveted Harcrest Estate pocket. Flat rectangular block.",
        listed_date="Yesterday",
    )


@pytest.fixture
def sample_raw_land():
    """Provides a baseline valid vacant titled land listing."""
    return RawListing(
        id="prop-002",
        title="Rare Vacant Titled Land - 720sqm",
        address="8 Cathies Lane",
        street_number="8",
        street_name="Cathies Lane",
        suburb="Wantirna South",
        postcode="3152",
        price_display="$1,050,000",
        price_min=1050000.0,
        price_max=1050000.0,
        land_size_sqm=720.0,
        estimated_frontage=18.0,
        estimated_depth=40.0,
        is_frontage_estimated=False,
        is_rectangular=True,
        property_type="land",
        sale_method="Private Sale",
        status="Available",
        agency_name="Ray White Wantirna",
        listing_url="https://www.domain.com.au/sample-prop-002",
        photo_url="https://images.unsplash.com/sample-photo-land.jpg",
        description="Vacant cleared allotment ready for building permits in prestigious Harcrest Estate vicinity.",
        listed_date="Today",
    )
