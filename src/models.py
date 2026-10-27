"""Data models for Melbourne SE KDRB & Vacant Lot Opportunity Finder."""

from typing import List, Optional
from pydantic import BaseModel, Field


class SuburbConfig(BaseModel):
    name: str
    postcode: str
    priority: int
    benchmark_land_sqm: float


class BuilderModel(BaseModel):
    builder: str
    model: str
    squares: int
    sqm: float
    min_width: float
    min_depth: float
    turnkey_cost: float


class BuilderCompatibility(BaseModel):
    builder: str
    model: str
    squares: int
    turnkey_cost: float
    fits: bool
    grand_total_cost: float
    notes: str


class ValuationResult(BaseModel):
    benchmark_land_value: float
    opening_offer_target: float
    recommended_max_buy: float
    estimated_demolition: float
    is_house: bool


class RawListing(BaseModel):
    id: str
    title: str
    address: str
    street_number: Optional[str] = None
    street_name: Optional[str] = None
    suburb: str
    postcode: str
    price_display: str
    price_min: Optional[float] = None
    price_max: Optional[float] = None
    land_size_sqm: Optional[float] = None
    estimated_frontage: Optional[float] = None
    estimated_depth: Optional[float] = None
    is_frontage_estimated: bool = False
    is_rectangular: bool = True
    facing_direction: Optional[str] = None  # e.g., "North", "South", "East", "West"
    property_type: str  # "house" or "land"
    sale_method: str  # "Private Sale", "Auction", "Expressions of Interest"
    status: str  # "Available", "Under Offer", "Sold"
    agency_name: str
    listing_url: str
    photo_url: str
    description: str
    listed_date: str


class EvaluatedProperty(BaseModel):
    listing: RawListing
    confidence_score: int  # 0 to 100
    valuation: ValuationResult
    builder_fits: List[BuilderCompatibility]
    best_fit_model: Optional[BuilderCompatibility] = None
    is_single_storey_neighbour_risk: bool = False
    is_secondary_pocket: bool = False
    is_steep_slope_risk: bool = False
    flags: List[str] = Field(default_factory=list)
    passes_gate: bool = True
    gate_failure_reasons: List[str] = Field(default_factory=list)
    is_shortlisted: bool = False
    is_disliked: bool = False
