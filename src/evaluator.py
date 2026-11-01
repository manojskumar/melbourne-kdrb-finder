"""Evaluation engine enforcing 100% precision gatekeeper, builder design compatibility,
neighbour height risk analysis, and valuation modeling.

Refactored to adhere strictly to SOLID principles:
- Single Responsibility Principle (SRP): Decomposed into dedicated Gatekeeper, ValuationService,
  BuilderCompatibilityService, RiskAnalyzer, and ConfidenceScorer.
- Open/Closed Principle (OCP): Gate checks and scoring components are isolated and extensible.
- Liskov Substitution Principle (LSP): Subcomponents implement clear contracts.
- Interface Segregation Principle (ISP): Focused interfaces for distinct domain responsibilities.
- Dependency Inversion Principle (DIP): PropertyEvaluator coordinates decoupled domain services.
"""

import re
import logging
from typing import List, Dict, Any, Tuple, Optional
from src.models import (
    RawListing,
    EvaluatedProperty,
    ValuationResult,
    BuilderCompatibility,
    BuilderModel,
    SuburbConfig,
)
from src.feedback import is_disliked, is_shortlisted, load_feedback

logger = logging.getLogger(__name__)


class Gatekeeper:
    """SRP: Enforces strict Boolean validation gates against raw listings."""

    HARD_LUXURY_ASSETS = re.compile(
        r"\b(?:tennis\s+court|swimming\s+pool|inground\s+pool|in-ground\s+pool|sauna|cinema|theatre|"
        r"palatial|mansion|5\s+bed(?:rooms?)?|6\s+bed(?:rooms?)?|7\s+bed(?:rooms?)?|"
        r"4\s+bath(?:rooms?)?|5\s+bath(?:rooms?)?)\b",
        re.IGNORECASE,
    )

    LUXURY_DWELLING = re.compile(
        r"\b(?:luxury\s+(?:home|residence|mansion|living)|luxurious\s+(?:home|residence|mansion)|"
        r"executive\s+residence|grand\s+residence|architecturally\s+designed\s+residence|fully\s+renovated)\b",
        re.IGNORECASE,
    )

    KDRB_KEYWORDS = re.compile(
        r"\b(?:knockdown|knock-down|knock\s+down|rebuild|demolish|demolition|land\s+value|"
        r"redevelopment|blank\s+canvas|original\s+condition|renovate\s+or\s+detonate|"
        r"builder|developer|stca|site\s+value|subdivide|subdivision)\b",
        re.IGNORECASE,
    )

    UNPRICED_TERMS = re.compile(
        r"\b(?:appointment|poa|price\s+on\s+application|contact\s+agent|call\s+agent|expression|eoi)\b",
        re.IGNORECASE,
    )

    def __init__(
        self,
        min_land_size: float = 650.0,
        min_price: float = 500000.0,
        max_price: float = 1100000.0,
        prefer_rectangular: bool = True,
        min_frontage: float = 16.0,
        min_depth: float = 36.0,
        suburbs_map: Optional[Dict[str, SuburbConfig]] = None,
        preferred_facing_direction: str = "Any",
    ):
        self.min_land_size = min_land_size
        self.min_price = min_price
        self.max_price = max_price
        self.prefer_rectangular = prefer_rectangular
        self.min_frontage = min_frontage
        self.min_depth = min_depth
        self.suburbs_map = suburbs_map or {}
        self.preferred_facing_direction = preferred_facing_direction or "Any"

    def validate(self, listing: RawListing) -> Tuple[bool, List[str]]:
        """Validates all strict criteria gates, returning (passes_gate, reasons)."""
        reasons: List[str] = []

        # Gate 1: Strict Land Size Cutoff (> 650m²)
        if not listing.land_size_sqm or listing.land_size_sqm <= self.min_land_size:
            reasons.append(
                f"Land size {listing.land_size_sqm}m² does not exceed strictly required >{self.min_land_size}m²"
            )

        # Gate 2: Availability Status
        if listing.status.lower() != "available":
            reasons.append(f"Listing status '{listing.status}' is not available for purchase")

        # Gate 3: Budget Range (Strict Budget Gate)
        price_eval = listing.price_min or listing.price_max or 0.0
        if price_eval != 0.0 and price_eval < self.min_price:
            reasons.append(
                f"Price {listing.price_display} is below minimum budget threshold ${self.min_price:,.0f}"
            )
        elif (
            (listing.price_min and listing.price_min > self.max_price)
            or (listing.price_max and listing.price_max > self.max_price)
            or (price_eval > self.max_price)
        ):
            reasons.append(f"Price {listing.price_display} exceeds budget cap of ${self.max_price:,.0f}")
        elif listing.price_min is None and listing.price_max is None and listing.land_size_sqm:
            suburb_conf = self.suburbs_map.get(listing.suburb.strip().lower())
            benchmark_land_val = (
                listing.land_size_sqm * suburb_conf.benchmark_land_sqm if suburb_conf else 0.0
            )
            if benchmark_land_val > self.max_price:
                reasons.append(
                    f"Unpriced listing ({listing.price_display}) benchmark land value ${benchmark_land_val:,.0f} exceeds budget cap of ${self.max_price:,.0f}"
                )
            else:
                text_corpus = f"{listing.title} {listing.description} {listing.price_display}".lower()
                is_kdrb = bool(self.KDRB_KEYWORDS.search(text_corpus))
                if self.HARD_LUXURY_ASSETS.search(text_corpus):
                    reasons.append(
                        f"Unpriced listing ({listing.price_display}) exhibits luxury dwelling markers (likely >${self.max_price:,.0f}, failing KDRB feasibility)"
                    )
                elif self.LUXURY_DWELLING.search(text_corpus) and not is_kdrb:
                    reasons.append(
                        f"Unpriced listing ({listing.price_display}) exhibits luxury dwelling markers (likely >${self.max_price:,.0f}, failing KDRB feasibility)"
                    )
                elif self.UNPRICED_TERMS.search(text_corpus) and not is_kdrb:
                    reasons.append(
                        f"Unpriced listing ({listing.price_display}) lacks a verified price guide within ${self.max_price:,.0f} and does not specify knockdown/land value"
                    )

        # Gate 4: Property Type
        if listing.property_type not in ["house", "land"]:
            reasons.append(f"Property type '{listing.property_type}' is not standalone house or land")

        # Gate 5: Rectangular Allotment & Custom Minimum Envelope Requirement
        if not listing.is_rectangular and self.prefer_rectangular:
            reasons.append("Lot geometry is irregular/battle-axe, failing rectangular envelope requirement")

        if not listing.is_frontage_estimated:
            if self.min_frontage > 16.0 and listing.estimated_frontage is not None and listing.estimated_frontage < self.min_frontage:
                reasons.append(
                    f"Verified frontage {listing.estimated_frontage}m is below configured minimum {self.min_frontage}m"
                )
            if self.min_depth > 36.0 and listing.estimated_depth is not None and listing.estimated_depth < self.min_depth:
                reasons.append(
                    f"Verified depth {listing.estimated_depth}m is below configured minimum {self.min_depth}m"
                )

        # Gate 6: Facing Direction Gate (as per user selection)
        if self.preferred_facing_direction and self.preferred_facing_direction.strip().lower() != "any":
            target_pref = self.preferred_facing_direction.strip().lower()
            prop_dir = (listing.facing_direction or "").strip().lower()

            matches = False
            if target_pref == "north":
                matches = prop_dir in ["north", "north rear"]
            elif target_pref == "north rear":
                matches = prop_dir == "north rear"
            else:
                matches = prop_dir == target_pref

            if not matches:
                reasons.append(
                    f"Property facing direction '{listing.facing_direction or 'Unspecified'}' does not match required orientation '{self.preferred_facing_direction}'"
                )

        return len(reasons) == 0, reasons


class ValuationService:
    """SRP: Calculates residual land value benchmarks, opening targets, and demolition costs."""

    def __init__(
        self,
        suburbs_map: Dict[str, SuburbConfig],
        demolition_cost: float = 25000.0,
        max_price: float = 1100000.0,
    ):
        self.suburbs_map = suburbs_map
        self.demolition_cost = demolition_cost
        self.max_price = max_price

    def calculate(self, listing: RawListing) -> ValuationResult:
        """Computes tactical negotiation and valuation targets."""
        suburb_conf = self.suburbs_map.get(listing.suburb.strip().lower())
        benchmark_rate = suburb_conf.benchmark_land_sqm if suburb_conf else 1200.0
        land_area = listing.land_size_sqm or 650.0
        benchmark_land_val = land_area * benchmark_rate

        quoted_min = listing.price_min or benchmark_land_val
        quoted_max = listing.price_max or quoted_min

        opening_target = min(quoted_min, benchmark_land_val) * 0.93
        max_buy = min(quoted_max, benchmark_land_val * 1.02, self.max_price)
        is_house = listing.property_type == "house"
        demo_cost = self.demolition_cost if is_house else 0.0

        return ValuationResult(
            benchmark_land_value=round(benchmark_land_val, 2),
            opening_offer_target=round(opening_target, 2),
            recommended_max_buy=round(max_buy, 2),
            estimated_demolition=demo_cost,
            is_house=is_house,
        )


class BuilderCompatibilityService:
    """SRP: Evaluates physical lot envelope against builder models and computes turnkey costs."""

    def __init__(
        self,
        builder_models: List[BuilderModel],
        default_width: float = 16.0,
        default_depth: float = 36.0,
    ):
        self.builder_models = builder_models
        self.default_width = default_width
        self.default_depth = default_depth

    def check_compatibility(
        self,
        listing: RawListing,
        base_purchase_price: float,
        demo_cost: float,
    ) -> Tuple[List[BuilderCompatibility], Optional[BuilderCompatibility]]:
        """Tests frontage, depth, and 35% Garden Area requirement across all builder designs."""
        results: List[BuilderCompatibility] = []
        lot_width = listing.estimated_frontage if listing.estimated_frontage is not None else self.default_width
        lot_depth = listing.estimated_depth if listing.estimated_depth is not None else self.default_depth
        land_area = listing.land_size_sqm or 650.0

        best_fit: Optional[BuilderCompatibility] = None

        for model in self.builder_models:
            fits = True
            notes = []

            # Frontage test
            if lot_width < model.min_width:
                fits = False
                notes.append(f"Width {lot_width}m < min {model.min_width}m")

            # Depth test
            if lot_depth < model.min_depth:
                fits = False
                notes.append(f"Depth {lot_depth}m < min {model.min_depth}m")

            # Victorian Garden Area check (35% uncovered area)
            # Ground footprint ~ 52% of total double-storey living
            ground_footprint = model.sqm * 0.52
            garden_area_available = (land_area - ground_footprint) / land_area
            if garden_area_available < 0.35:
                fits = False
                notes.append("Fails 35% Garden Area requirement")

            if fits:
                notes.append("Fits Envelope & Setbacks")

            grand_total = base_purchase_price + model.turnkey_cost + demo_cost

            compat = BuilderCompatibility(
                builder=model.builder,
                model=model.model,
                squares=model.squares,
                turnkey_cost=model.turnkey_cost,
                fits=fits,
                grand_total_cost=grand_total,
                notes=", ".join(notes),
            )
            results.append(compat)

            # Choose best fit as the highest square model that still fits
            if fits and (best_fit is None or model.squares > best_fit.squares):
                best_fit = compat

        if not best_fit and results:
            best_fit = results[0]

        return results, best_fit


class RiskAnalyzer:
    """SRP: Identifies soft planning risks (single-storey neighbours, secondary pockets, steep topography)."""

    DOUBLE_STOREY_MARKERS = [
        "double storey street",
        "surrounded by multi-million dollar",
        "prestigious multi-storey",
        "surrounded by luxury homes",
        "luxury mansions",
        "modern double storey",
    ]

    NEIGHBOUR_BOUNDARY_PATTERN = re.compile(
        r"(?:(?:neighbour(?:s|ing)?|next\s+door|adjacent|boundary|flanked\s+by)\s+(?:is|are|features?|with)?\s*(?:a\s*)?single\s*(?:level|storey)|single\s*(?:level|storey)\s+(?:neighbour(?:s|ing)?|next\s+door|adjoining|adjacent|boundary))",
        re.IGNORECASE,
    )

    SLOPE_PATTERN = re.compile(
        r"(?:sloping|steep\s+fall|steep\s+slope|undulating\s+terrain|retaining\s+walls?|heavy\s+fall|significant\s+slope)",
        re.IGNORECASE,
    )

    def __init__(self, localities: List[str]):
        self.localities = localities

    def check_single_storey_neighbours(self, listing: RawListing) -> Tuple[bool, str]:
        """Detects if immediate neighbours are single-storey homes via boundary context."""
        text = f"{listing.title} {listing.description}".lower()

        if any(term in text for term in self.DOUBLE_STOREY_MARKERS):
            return False, ""

        if self.NEIGHBOUR_BOUNDARY_PATTERN.search(text):
            return True, "⚠️ Fit: Not Ideal (Single-Storey Neighbour Detected on Boundary)"

        return False, ""

    def check_pocket_character(self, listing: RawListing) -> Tuple[bool, str]:
        """Detects if the property is located in an elite estate vs a secondary pocket."""
        text = f"{listing.address} {listing.title} {listing.description}".lower()

        if any(loc in text for loc in self.localities):
            return False, ""

        return True, "ℹ️ Pocket: Secondary Suburban Pocket (-10%)"

    def check_topography_slope(self, listing: RawListing) -> Tuple[bool, str]:
        """Detects steep topography or site fall requiring retaining walls / drop-edge beams."""
        text = f"{listing.title} {listing.description}".lower()
        if re.search(r"\b(?:non-sloping|not\s+sloping|no\s+retaining\s+walls?|without\s+slope)\b", text):
            return False, ""
        if self.SLOPE_PATTERN.search(text):
            return True, "⚠️ Topography: Site Fall Detected (Recommend +$50k Site Cost Buffer)"
        return False, ""


class ConfidenceScorer:
    """SRP: Computes the 0-100 composite match score based on attributes and penalties."""

    SUBURB_WEIGHTS = {
        1: 25,  # Wantirna South
        2: 24,  # Glen Waverley
        3: 22,  # Wheelers Hill
        4: 20,  # Mount Waverley
        5: 18,  # Wantirna
        6: 16,  # Rowville
        7: 14,  # Lysterfield
        8: 12,  # Burwood East
    }

    def __init__(
        self,
        max_price: float,
        localities: List[str],
        preferred_facing_direction: str = "North",
        prefer_private_sale: bool = True,
    ):
        self.max_price = max_price
        self.localities = localities
        self.preferred_facing_direction = preferred_facing_direction
        self.prefer_private_sale = prefer_private_sale

    def calculate_score(
        self,
        listing: RawListing,
        suburb_conf: Optional[SuburbConfig],
        is_single_storey_risk: bool,
        is_secondary_pocket: bool,
    ) -> int:
        """Calculates final score between 0 and 100."""
        score = 0

        # 1. Sale Method (Max 15 pts)
        if not self.prefer_private_sale:
            score += 15
        elif listing.sale_method == "Private Sale":
            score += 15
        elif listing.sale_method == "Expressions of Interest":
            score += 12
        else:  # Auction
            score += 5

        # 2. Land Size (Max 25 pts)
        land = listing.land_size_sqm or 650.0
        if land >= 800:
            score += 25
        elif land >= 720:
            score += 20
        elif land > 650:
            score += 15

        # 3. Suburb Priority (Max 25 pts)
        if suburb_conf:
            score += self.SUBURB_WEIGHTS.get(suburb_conf.priority, 10)
        else:
            score += 10

        # 4. Price Proximity (Max 20 pts)
        price_val = listing.price_min or self.max_price
        if price_val <= 1000000:
            score += 20
        elif price_val <= 1100000:
            score += 14
        elif price_val <= 1200000:
            score += 8
        else:
            score += 4

        # 5. Prestige Pocket & Elite Street Keywords (Max 15 pts)
        text = f"{listing.title} {listing.description}".lower()
        if any(loc in text for loc in self.localities) or "court" in text or "views" in text:
            score += 15
        else:
            score += 5

        # 6. Preferred Orientation Bonus (Max 10 pts bonus for preferred facing aspect e.g. North)
        if listing.facing_direction:
            pref = self.preferred_facing_direction
            matched = False
            if pref:
                pref_lower = pref.lower()
                dir_lower = listing.facing_direction.lower()
                if pref_lower in ["", "any", "none"]:
                    matched = False
                elif pref_lower == "north":
                    matched = dir_lower in ["north", "north rear"]
                elif pref_lower == "north rear":
                    matched = (dir_lower == "north rear")
                elif pref_lower in dir_lower:
                    matched = True

            if matched:
                score += 10

        # Soft Risk Penalties
        if is_single_storey_risk:
            score -= 10
        if is_secondary_pocket:
            score -= 10

        return max(0, min(100, score))


class PropertyEvaluator:
    """Facade / Coordinator coordinating the evaluation pipeline while preserving public signatures."""

    def __init__(
        self,
        config: Dict[str, Any],
        feedback_store: Optional[Dict[str, Any]] = None,
        feedback_path: Optional[str] = None,
    ):
        self.config = config
        self.feedback_store = (
            feedback_store
            if feedback_store is not None
            else load_feedback(feedback_path)
        )
        self.min_land_size = float(config.get("min_land_size", 650.0))
        self.max_price = float(config.get("max_price", 1100000.0))
        self.min_price = float(config.get("min_price", 500000.0))
        self.min_frontage = float(config.get("min_frontage_meters", 16.0))
        self.min_depth = float(config.get("min_depth_meters", 36.0))
        self.demolition_cost = float(config.get("demolition_cost_estimate", 25000.0))
        self.suburbs_map: Dict[str, SuburbConfig] = {
            s["name"].strip().lower(): SuburbConfig(**s) for s in config.get("suburbs", [])
        }
        self.localities: List[str] = [loc.lower() for loc in config.get("localities", [])]
        self.builder_models: List[BuilderModel] = [
            BuilderModel(**m) for m in config.get("builder_models", [])
        ]

        raw_pref = config.get("preferred_facing_direction")
        if raw_pref is not None:
            self.preferred_facing_direction = str(raw_pref).strip()
            self.scorer_facing_direction = self.preferred_facing_direction
        else:
            self.preferred_facing_direction = "Any"
            self.scorer_facing_direction = "North"
        self.prefer_private_sale = bool(config.get("prefer_private_sale", True))

        # Domain service delegates
        self.gatekeeper = Gatekeeper(
            min_land_size=self.min_land_size,
            min_price=self.min_price,
            max_price=self.max_price,
            prefer_rectangular=self.config.get("prefer_rectangular_allotment", True),
            min_frontage=self.min_frontage,
            min_depth=self.min_depth,
            suburbs_map=self.suburbs_map,
            preferred_facing_direction=self.preferred_facing_direction,
        )
        self.valuation_service = ValuationService(
            suburbs_map=self.suburbs_map,
            demolition_cost=self.demolition_cost,
            max_price=self.max_price,
        )
        self.builder_service = BuilderCompatibilityService(
            builder_models=self.builder_models,
            default_width=self.min_frontage,
            default_depth=self.min_depth,
        )
        self.risk_analyzer = RiskAnalyzer(localities=self.localities)
        self.scorer = ConfidenceScorer(
            max_price=self.max_price,
            localities=self.localities,
            preferred_facing_direction=self.scorer_facing_direction,
            prefer_private_sale=self.prefer_private_sale,
        )

    def evaluate(self, listing: RawListing) -> EvaluatedProperty:
        """Evaluates a raw listing against the 100% precision gate, builder models, and scoring."""
        # 1. Gatekeeper Validation
        passes_gate, reasons = self.gatekeeper.validate(listing)

        # Check user feedback preferences (Shortlist / Dislike)
        disliked = is_disliked(
            address=listing.address,
            suburb=listing.suburb,
            listing_id=listing.id,
            store=self.feedback_store,
        )
        shortlisted = is_shortlisted(
            address=listing.address,
            suburb=listing.suburb,
            listing_id=listing.id,
            store=self.feedback_store,
        )

        if disliked:
            passes_gate = False
            reasons.append("Disliked by user (suppressed from alerts)")

        # 2. Valuation & Financial Guidance
        valuation = self.valuation_service.calculate(listing)

        # 3. Builder Design Compatibility
        quoted_min = listing.price_min or valuation.benchmark_land_value
        builder_fits, best_fit = self.builder_service.check_compatibility(
            listing=listing,
            base_purchase_price=quoted_min,
            demo_cost=valuation.estimated_demolition,
        )

        # Gate 6: Ensure at least one flagship builder design fits the lot envelope
        if passes_gate and not any(b.fits for b in builder_fits):
            passes_gate = False
            reasons.append("Site dimensions fail envelope requirements for all 5 target builder designs")

        # 4. Soft Risk Checks
        is_single_storey_risk, neighbour_flag = self.risk_analyzer.check_single_storey_neighbours(listing)
        is_secondary_pocket, pocket_flag = self.risk_analyzer.check_pocket_character(listing)
        is_steep_slope_risk, slope_flag = self.risk_analyzer.check_topography_slope(listing)

        flags = []
        if neighbour_flag:
            flags.append(neighbour_flag)
        if pocket_flag:
            flags.append(pocket_flag)
        if slope_flag:
            flags.append(slope_flag)
        if listing.facing_direction:
            pref = self.scorer_facing_direction
            matched = False
            if pref:
                pref_lower = pref.lower()
                dir_lower = listing.facing_direction.lower()
                if pref_lower in ["", "any", "none"]:
                    matched = False
                elif pref_lower == "north":
                    matched = dir_lower in ["north", "north rear"]
                elif pref_lower == "north rear":
                    matched = (dir_lower == "north rear")
                elif pref_lower in dir_lower:
                    matched = True

            if matched:
                flags.append(f"🧭 Orientation: {listing.facing_direction}-Facing Allotment (+10 pts bonus)")
            else:
                flags.append(f"🧭 Orientation: {listing.facing_direction}-Facing Allotment")

        # 5. Composite Confidence Scoring
        suburb_conf = self.suburbs_map.get(listing.suburb.strip().lower())
        confidence_score = self.scorer.calculate_score(
            listing=listing,
            suburb_conf=suburb_conf,
            is_single_storey_risk=is_single_storey_risk,
            is_secondary_pocket=is_secondary_pocket,
        )

        if shortlisted:
            flags.insert(0, "⭐ User Shortlist: Selected for ongoing tracking")
            confidence_score = min(100, confidence_score + 5)

        return EvaluatedProperty(
            listing=listing,
            confidence_score=confidence_score,
            valuation=valuation,
            builder_fits=builder_fits,
            best_fit_model=best_fit,
            is_single_storey_neighbour_risk=is_single_storey_risk,
            is_secondary_pocket=is_secondary_pocket,
            is_steep_slope_risk=is_steep_slope_risk,
            flags=flags,
            passes_gate=passes_gate,
            gate_failure_reasons=reasons,
            is_shortlisted=shortlisted,
            is_disliked=disliked,
        )

    # Backward-compatible private delegators
    def _check_builder_compatibility(
        self, listing: RawListing, base_purchase_price: float, demo_cost: float
    ) -> Tuple[List[BuilderCompatibility], Optional[BuilderCompatibility]]:
        return self.builder_service.check_compatibility(listing, base_purchase_price, demo_cost)

    def _check_single_storey_neighbours(self, listing: RawListing) -> Tuple[bool, str]:
        return self.risk_analyzer.check_single_storey_neighbours(listing)

    def _check_pocket_character(self, listing: RawListing) -> Tuple[bool, str]:
        return self.risk_analyzer.check_pocket_character(listing)

    def _check_topography_slope(self, listing: RawListing) -> Tuple[bool, str]:
        return self.risk_analyzer.check_topography_slope(listing)

    def _calculate_confidence_score(
        self,
        listing: RawListing,
        suburb_conf: Optional[SuburbConfig],
        is_single_storey_risk: bool,
        is_secondary_pocket: bool,
    ) -> int:
        return self.scorer.calculate_score(listing, suburb_conf, is_single_storey_risk, is_secondary_pocket)
