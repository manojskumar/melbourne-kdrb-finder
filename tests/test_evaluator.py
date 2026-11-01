"""Unit tests for PropertyEvaluator enforcing Arrange-Act-Assert (AAA) pattern.
Covers happy paths, boundary limits, malformed inputs, builder compatibility, and risk adjusters.
"""

import pytest
from src.evaluator import PropertyEvaluator
from src.models import RawListing


class TestPropertyEvaluatorGatekeeper:
    """Tests the 100% precision gatekeeper rules."""

    def test_happy_path_kdrb_house(self, base_config, sample_raw_house):
        # Arrange
        evaluator = PropertyEvaluator(base_config)

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.passes_gate is True
        assert len(result.gate_failure_reasons) == 0
        assert result.confidence_score >= 85
        assert result.valuation.is_house is True
        assert result.valuation.estimated_demolition == 25000.0
        assert result.best_fit_model is not None
        assert result.best_fit_model.fits is True

    def test_happy_path_vacant_land(self, base_config, sample_raw_land):
        # Arrange
        evaluator = PropertyEvaluator(base_config)

        # Act
        result = evaluator.evaluate(sample_raw_land)

        # Assert
        assert result.passes_gate is True
        assert len(result.gate_failure_reasons) == 0
        assert result.valuation.is_house is False
        assert result.valuation.estimated_demolition == 0.0
        assert result.confidence_score >= 80

    @pytest.mark.parametrize(
        "land_size, expected_pass",
        [
            (649.0, False),    # Below minimum
            (650.0, False),    # Exact boundary (strictly > 650 required)
            (650.1, True),     # Minimum passing boundary
            (760.0, True),     # Well above minimum
            (None, False),     # Null/Missing land area
            (0.0, False),      # Zero land area
            (-100.0, False),   # Negative land area
        ],
    )
    def test_boundary_land_size(self, base_config, sample_raw_house, land_size, expected_pass):
        # Arrange
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.land_size_sqm = land_size

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.passes_gate is expected_pass
        if not expected_pass:
            assert any("strictly required >650" in r for r in result.gate_failure_reasons)

    @pytest.mark.parametrize(
        "status, expected_pass",
        [
            ("Available", True),
            ("AVAILABLE", True),
            ("available", True),
            ("Under Offer", False),
            ("under contract", False),
            ("Deposit Taken", False),
            ("Sold", False),
            ("Passed In", False),
            ("", False),
        ],
    )
    def test_boundary_availability_status(self, base_config, sample_raw_house, status, expected_pass):
        # Arrange
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.status = status

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.passes_gate is expected_pass
        if not expected_pass:
            assert any("not available for purchase" in r for r in result.gate_failure_reasons)

    @pytest.mark.parametrize(
        "p_min, p_max, expected_pass",
        [
            (490000.0, 499000.0, False),    # Sub-500k minimum boundary fail
            (500000.0, 950000.0, True),     # Exactly at min threshold
            (980000.0, 1050000.0, True),    # Within standard budget
            (1100000.0, 1100000.0, True),   # Exactly at max price
            (1050000.0, 1180000.0, False),  # Exceeds max budget cap of $1.1M (strict price filter, no buffer)
            (1150000.0, 1200000.0, False),  # p_min > $1.1M exceeds max budget cap
            (1220000.0, 1250000.0, False),  # Exceeds max budget + buffer
            (-50000.0, -10000.0, False),    # Negative price rejected
            (0.0, 0.0, True),               # Zero price guide falls back to benchmark land valuation
            (None, None, True),             # Unpriced / Auction fallback
        ],
    )
    def test_boundary_price_gates(self, base_config, sample_raw_house, p_min, p_max, expected_pass):
        # Arrange
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.price_min = p_min
        sample_raw_house.price_max = p_max

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.passes_gate is expected_pass
        if not expected_pass:
            assert any("exceeds budget cap" in r or "below minimum budget" in r for r in result.gate_failure_reasons)

    @pytest.mark.parametrize(
        "prop_type, expected_pass",
        [
            ("house", True),
            ("land", True),
            ("unit", False),
            ("apartment", False),
            ("townhouse", False),
            ("villa", False),
            ("commercial", False),
            ("", False),
        ],
    )
    def test_malformed_property_types(self, base_config, sample_raw_house, prop_type, expected_pass):
        # Arrange
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.property_type = prop_type

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.passes_gate is expected_pass
        if not expected_pass:
            assert any("not standalone house or land" in r for r in result.gate_failure_reasons)

    def test_irregular_lot_geometry_rejection(self, base_config, sample_raw_house):
        # Arrange: Irregular / battle-axe lot
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.is_rectangular = False

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.passes_gate is False
        assert any("failing rectangular envelope requirement" in r for r in result.gate_failure_reasons)

    def test_gatekeeper_enforces_facing_direction_selection(self, base_config, sample_raw_house):
        # Arrange: User selected "South" facing direction
        base_config["preferred_facing_direction"] = "South"
        evaluator = PropertyEvaluator(base_config)

        # Case 1: South-facing property passes
        sample_raw_house.facing_direction = "South"
        res_south = evaluator.evaluate(sample_raw_house)
        assert res_south.passes_gate is True

        # Case 2: North-facing property rejected by Gate 6
        sample_raw_house.facing_direction = "North"
        res_north = evaluator.evaluate(sample_raw_house)
        assert res_north.passes_gate is False
        assert any("does not match required orientation 'South'" in r for r in res_north.gate_failure_reasons)

        # Case 3: Unspecified facing direction rejected when specific preference is active
        sample_raw_house.facing_direction = None
        res_unspecified = evaluator.evaluate(sample_raw_house)
        assert res_unspecified.passes_gate is False
        assert any("Property facing direction 'Unspecified' does not match required orientation 'South'" in r for r in res_unspecified.gate_failure_reasons)

    def test_gatekeeper_allows_all_when_facing_direction_is_any(self, base_config, sample_raw_house):
        # Arrange: User selected "Any" facing direction
        base_config["preferred_facing_direction"] = "Any"
        evaluator = PropertyEvaluator(base_config)

        for direction in ["North", "South", "East", "West", None]:
            sample_raw_house.facing_direction = direction
            result = evaluator.evaluate(sample_raw_house)
            assert result.passes_gate is True

    def test_gatekeeper_north_allows_north_and_north_rear(self, base_config, sample_raw_house):
        # Arrange: User selected "North" facing direction
        base_config["preferred_facing_direction"] = "North"
        evaluator = PropertyEvaluator(base_config)

        sample_raw_house.facing_direction = "North"
        assert evaluator.evaluate(sample_raw_house).passes_gate is True

        sample_raw_house.facing_direction = "North Rear"
        assert evaluator.evaluate(sample_raw_house).passes_gate is True

        sample_raw_house.facing_direction = "South"
        res = evaluator.evaluate(sample_raw_house)
        assert res.passes_gate is False
        assert any("does not match required orientation 'North'" in r for r in res.gate_failure_reasons)


class TestBuilderDesignCompatibility:
    """Tests the physical building envelope checks and turnkey financial calculations."""

    def test_grand_total_turnkey_math_house(self, base_config, sample_raw_house):
        # Arrange: $980k purchase price, house with $25k demo
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.price_min = 980000.0

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        # Beachwood Yarra 520: $980k + $1.0M + $25k demo = $2.005M ($2,005,000)
        beachwood = next(b for b in result.builder_fits if b.builder == "Beachwood Homes")
        assert beachwood.grand_total_cost == 980000.0 + 1000000.0 + 25000.0

        # Metricon Nouvelle 57: $980k + $1.3M + $25k demo = $2.305M ($2,305,000)
        nouvelle57 = next(b for b in result.builder_fits if b.builder == "Metricon" and b.squares == 57)
        assert nouvelle57.grand_total_cost == 980000.0 + 1300000.0 + 25000.0

        # Metricon Nouvelle 64: $980k + $1.5M + $25k demo = $2.505M ($2,505,000)
        nouvelle64 = next(b for b in result.builder_fits if b.builder == "Metricon" and b.squares == 64)
        assert nouvelle64.grand_total_cost == 980000.0 + 1500000.0 + 25000.0

    def test_grand_total_turnkey_math_land_zero_demolition(self, base_config, sample_raw_land):
        # Arrange: $1.05M land purchase price, $0 demo
        evaluator = PropertyEvaluator(base_config)
        sample_raw_land.price_min = 1050000.0

        # Act
        result = evaluator.evaluate(sample_raw_land)

        # Assert: Turnkey should NOT include demolition
        vantage = next(b for b in result.builder_fits if b.model == "Vantage Provincial 54+")
        assert vantage.grand_total_cost == 1050000.0 + 1000000.0 + 0.0

    def test_narrow_frontage_compatibility_failure(self, base_config, sample_raw_house):
        # Arrange: Lot frontage 15.5m (Too narrow for Metricon Nouvelle 57 which requires >=16.0m)
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.estimated_frontage = 15.5

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        nouvelle57 = next(b for b in result.builder_fits if b.builder == "Metricon" and b.squares == 57)
        assert nouvelle57.fits is False
        assert "Width 15.5m < min 16.0m" in nouvelle57.notes

    def test_shallow_depth_compatibility_failure(self, base_config, sample_raw_house):
        # Arrange: Lot depth 33.0m (Too shallow for Metricon Nouvelle 57 which requires >=36.0m)
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.estimated_depth = 33.0

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        nouvelle57 = next(b for b in result.builder_fits if b.builder == "Metricon" and b.squares == 57)
        assert nouvelle57.fits is False
        assert "Depth 33.0m < min 36.0m" in nouvelle57.notes

    def test_garden_area_clause55_boundary(self, base_config, sample_raw_house):
        # Arrange: Lot with land size 655m² and a hypothetical mega design with 850m² living
        # Ground footprint = 850 * 0.52 = 442m².
        # Permeable garden area available = (655 - 442) / 655 = 213 / 655 = 32.5% (< 35% minimum)
        base_config["builder_models"].append({
            "builder": "Custom Mega",
            "model": "Palace 85",
            "squares": 85,
            "sqm": 850.0,
            "min_width": 16.0,
            "min_depth": 36.0,
            "turnkey_cost": 2000000.0,
        })
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.land_size_sqm = 655.0

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Custom Mega Palace 85 fails 35% Garden Area requirement
        mega = next(b for b in result.builder_fits if b.model == "Palace 85")
        assert mega.fits is False
        assert "Fails 35% Garden Area requirement" in mega.notes


class TestRiskAdjustersAndScoring:
    """Tests the soft risk adjusters and boundary regex context."""

    def test_self_referential_description_does_not_trigger_neighbour_penalty(self, base_config, sample_raw_house):
        # Arrange: Subject house itself is a single storey 1970s brick home (Standard KDRB listing)
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = "Original 1970s single storey brick home ready for demolition. Set on 760sqm."

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Must NOT penalize the property or flag neighbor fit
        assert result.is_single_storey_neighbour_risk is False
        assert not any("Single-Storey Neighbour" in flag for flag in result.flags)

    def test_explicit_neighbour_boundary_triggers_penalty(self, base_config, sample_raw_house):
        # Arrange: Listing text explicitly notes neighbour is a single storey home
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = (
            "Great rectangular block in Wantirna South. The adjoining neighbour next door is a single level cottage."
        )

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Must apply -10% penalty and display warning badge
        assert result.is_single_storey_neighbour_risk is True
        assert any("Single-Storey Neighbour Detected on Boundary" in flag for flag in result.flags)

    def test_inverted_neighbour_grammar_triggers_penalty(self, base_config, sample_raw_house):
        # Arrange: Listing text notes "quiet single level neighbours on the west boundary"
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = (
            "Convenient location in Wantirna. Established brick home with quiet single level neighbours on the boundary."
        )

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Must apply -10% penalty
        assert result.is_single_storey_neighbour_risk is True
        assert any("Single-Storey Neighbour Detected on Boundary" in flag for flag in result.flags)

    def test_double_storey_street_context_suppresses_neighbour_risk(self, base_config, sample_raw_house):
        # Arrange: Double storey luxury context explicitly mentioned
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = (
            "Double storey street surrounded by luxury homes. Original single level home ready to rebuild."
        )

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.is_single_storey_neighbour_risk is False

    def test_secondary_pocket_penalty(self, base_config, sample_raw_house):
        # Arrange: Property not located in an elite estate or recognized locality
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.address = "12 Generic Arterial Way"
        sample_raw_house.title = "Good Land in Standard Street"
        sample_raw_house.description = "Decent block of land close to main shops."

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Must receive secondary pocket -10% deduction
        assert result.is_secondary_pocket is True
        assert any("Secondary Suburban Pocket" in flag for flag in result.flags)

    def test_valuation_negotiation_targets(self, base_config, sample_raw_house):
        # Arrange: 760sqm in Wantirna South (Benchmark = $1,250/sqm -> $950,000 land value)
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.land_size_sqm = 760.0
        sample_raw_house.price_min = 980000.0

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        expected_benchmark = 760.0 * 1250.0  # $950,000
        assert result.valuation.benchmark_land_value == expected_benchmark
        # Opening target = min(quoted $980k, benchmark $950k) * 0.93 = $950k * 0.93 = $883,500
        assert result.valuation.opening_offer_target == 950000.0 * 0.93

    def test_zero_builder_fits_fails_gatekeeper(self, base_config, sample_raw_house):
        # Arrange: Lot with narrow 14.0m frontage (fails all 5 models requiring >= 15.6m)
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.estimated_frontage = 14.0

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Must fail gatekeeper
        assert result.passes_gate is False
        assert any("fail envelope requirements for all 5" in r for r in result.gate_failure_reasons)

    def test_suburb_whitespace_normalization(self, base_config, sample_raw_house):
        # Arrange: Suburb has trailing whitespace
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.suburb = "Wantirna South  "
        sample_raw_house.land_size_sqm = 700.0

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Must correctly look up Wantirna South benchmark rate ($1,250/sqm)
        assert result.valuation.benchmark_land_value == 700.0 * 1250.0

    def test_north_facing_direction_awards_score_bonus(self, base_config, sample_raw_house):
        # Arrange
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.facing_direction = None
        base_result = evaluator.evaluate(sample_raw_house)

        sample_raw_house.facing_direction = "North"

        # Act
        north_result = evaluator.evaluate(sample_raw_house)

        # Assert: +10 bonus points awarded
        assert north_result.confidence_score == min(100, base_result.confidence_score + 10)
        assert any("Orientation: North-Facing Allotment (+10 pts bonus)" in flag for flag in north_result.flags)

    def test_non_preferred_facing_direction_receives_no_bonus(self, base_config, sample_raw_house):
        # Arrange
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.facing_direction = None
        base_result = evaluator.evaluate(sample_raw_house)

        sample_raw_house.facing_direction = "South"

        # Act
        south_result = evaluator.evaluate(sample_raw_house)

        # Assert: No bonus points awarded
        assert south_result.confidence_score == base_result.confidence_score
        assert any("Orientation: South-Facing Allotment" in flag for flag in south_result.flags)
        assert not any("+10 pts bonus" in flag for flag in south_result.flags)

    def test_custom_orientation_preference(self, base_config, sample_raw_house):
        # Arrange: User configures "East" as preferred facing direction
        base_config["preferred_facing_direction"] = "East"
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.facing_direction = "East"

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert any("Orientation: East-Facing Allotment (+10 pts bonus)" in flag for flag in result.flags)

    def test_score_clamped_at_100_maximum(self, base_config, sample_raw_house):
        # Arrange: Maximum score conditions (Private Sale, 850sqm, Suburb priority 1, $900k, prestige pocket, North facing)
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.sale_method = "Private Sale"
        sample_raw_house.land_size_sqm = 900.0
        sample_raw_house.suburb = "Wantirna South"
        sample_raw_house.price_min = 850000.0
        sample_raw_house.facing_direction = "North"

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.confidence_score <= 100
        assert result.confidence_score == 100

    def test_topography_slope_detection(self, base_config, sample_raw_house):
        # Arrange: Listing describes a sloping site
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = "Magnificent sloping block with elevated views across Dandenong Ranges."

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Flags steep slope risk with advisory buffer flag
        assert result.is_steep_slope_risk is True
        assert any("Topography: Site Fall Detected (Recommend +$50k Site Cost Buffer)" in flag for flag in result.flags)

    def test_topography_retaining_wall_and_steep_fall(self, base_config, sample_raw_house):
        # Arrange: Listing notes steep fall and retaining walls
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = "Large parcel with steep fall towards the rear; retaining wall required for slab."

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert
        assert result.is_steep_slope_risk is True
        assert any("Topography: Site Fall Detected" in flag for flag in result.flags)

    def test_flat_topography_no_slope_risk(self, base_config, sample_raw_house):
        # Arrange: Completely flat level allotment
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = "Completely flat level allotment ready for a double storey dream build."

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: No slope risk or buffer flags
        assert result.is_steep_slope_risk is False
        assert not any("Topography" in flag for flag in result.flags)

    def test_topography_negation_suppresses_slope_risk(self, base_config, sample_raw_house):
        # Arrange: Description mentions negation phrases like "non-sloping" or "no retaining walls"
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.description = "Magnificent prime block in Wantirna South, completely flat and non-sloping with no retaining walls required."

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Must NOT trigger topography slope risk or buffer flags
        assert result.is_steep_slope_risk is False
        assert not any("Topography" in flag for flag in result.flags)

    def test_north_rear_facing_direction_awards_bonus_under_north_preference(self, base_config, sample_raw_house):
        # Arrange: Default config has preferred_facing_direction = "North"
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.facing_direction = None
        base_result = evaluator.evaluate(sample_raw_house)

        sample_raw_house.facing_direction = "North Rear"

        # Act
        result = evaluator.evaluate(sample_raw_house)

        # Assert: Qualifies for the +10 pts orientation bonus as a north solar aspect
        assert result.confidence_score == min(100, base_result.confidence_score + 10)
        assert any("Orientation: North Rear-Facing Allotment (+10 pts bonus)" in flag for flag in result.flags)

    def test_north_rear_strict_preference(self, base_config, sample_raw_house):
        # Arrange: User specifically sets preferred_facing_direction to "North Rear"
        base_config["preferred_facing_direction"] = "North Rear"
        evaluator = PropertyEvaluator(base_config)

        # Case A: North Rear property
        sample_raw_house.facing_direction = "North Rear"
        rear_result = evaluator.evaluate(sample_raw_house)

        # Case B: Standard North frontage property
        sample_raw_house.facing_direction = "North"
        front_result = evaluator.evaluate(sample_raw_house)

        # Assert: North Rear gets bonus, Front North does not when strict "North Rear" preferred
        assert any("Orientation: North Rear-Facing Allotment (+10 pts bonus)" in flag for flag in rear_result.flags)
        assert not any("Orientation: North-Facing Allotment (+10 pts bonus)" in flag for flag in front_result.flags)

    def test_unpriced_auction_rejected_when_benchmark_land_value_exceeds_budget(self, base_config, sample_raw_house):
        """PO-2 Regression test: Unpriced 'Auction' / 'Contact Agent' listings whose suburb benchmark land value exceeds max_price * 1.1 must be rejected by Gatekeeper."""
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.suburb = "Glen Waverley"  # $1,650/m² benchmark
        sample_raw_house.land_size_sqm = 880.0     # Benchmark land value = $1,452,000 (> $1.1M * 1.1 = $1.21M)
        sample_raw_house.price_display = "Auction"
        sample_raw_house.price_min = None
        sample_raw_house.price_max = None

        result = evaluator.evaluate(sample_raw_house)

        assert result.passes_gate is False
        assert any("benchmark land value $1,452,000 exceeds budget cap" in r for r in result.gate_failure_reasons)

    def test_prefer_private_sale_toggle_controls_auction_scoring(self, base_config, sample_raw_house):
        """PO-3 Regression test: Unchecking 'prefer_private_sale' in UI removes the -10pt Auction penalty."""
        sample_raw_house.sale_method = "Auction"
        sample_raw_house.facing_direction = None

        # 1. Default prefer_private_sale=True -> Auction gets 5 pts
        base_config["prefer_private_sale"] = True
        eval_prefer_priv = PropertyEvaluator(base_config)
        score_with_penalty = eval_prefer_priv.evaluate(sample_raw_house).confidence_score

        # 2. prefer_private_sale=False -> Auction gets full 15 pts (+10 pts higher)
        base_config["prefer_private_sale"] = False
        eval_no_pref = PropertyEvaluator(base_config)
        score_without_penalty = eval_no_pref.evaluate(sample_raw_house).confidence_score

        assert score_without_penalty == min(100, score_with_penalty + 10)

    def test_custom_min_frontage_and_depth_gatekeeper_enforcement(self, base_config, sample_raw_house):
        """PO-2/PO-3 Regression test: Custom min_frontage_meters / min_depth_meters (>16m / >36m) in config are enforced by Gatekeeper."""
        base_config["min_frontage_meters"] = 18.5
        base_config["min_depth_meters"] = 42.0
        evaluator = PropertyEvaluator(base_config)

        sample_raw_house.estimated_frontage = 17.8
        sample_raw_house.estimated_depth = 40.0
        sample_raw_house.is_frontage_estimated = False

        result = evaluator.evaluate(sample_raw_house)

        assert result.passes_gate is False
        assert any("Verified frontage 17.8m is below configured minimum 18.5m" in r for r in result.gate_failure_reasons)
        assert any("Verified depth 40.0m is below configured minimum 42.0m" in r for r in result.gate_failure_reasons)

    def test_unpriced_luxury_residence_rejected_by_gatekeeper(self, base_config, sample_raw_house):
        """Regression test for 12 Jenkins Court: Luxury homes with hidden prices (Inspection By Appointment Only)
        must be rejected by Gatekeeper due to luxury markers even if land size * benchmark is within budget cap.
        """
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.address = "12 Jenkins Court"
        sample_raw_house.suburb = "Wantirna"
        sample_raw_house.land_size_sqm = 900.0  # 900 * 1150 = $1,035,000 (within $1.1M cap)
        sample_raw_house.price_display = "Inspection By Appointment Only"
        sample_raw_house.price_min = None
        sample_raw_house.price_max = None
        sample_raw_house.title = "Grand Palatial Executive Residence with Inground Swimming Pool"
        sample_raw_house.description = "Magnificent 5 bedroom luxury home with championship tennis court and palatial finishes."

        result = evaluator.evaluate(sample_raw_house)

        assert result.passes_gate is False
        assert any("exhibits luxury dwelling markers" in r for r in result.gate_failure_reasons)

    def test_unpriced_hidden_price_without_kdrb_keywords_rejected(self, base_config, sample_raw_house):
        """Unpriced listings with 'Contact Agent' / 'Inspection By Appointment' lacking knockdown keywords are rejected."""
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.address = "25 Secret Way"
        sample_raw_house.suburb = "Wantirna"
        sample_raw_house.land_size_sqm = 750.0
        sample_raw_house.price_display = "Inspection By Appointment Only"
        sample_raw_house.price_min = None
        sample_raw_house.price_max = None
        sample_raw_house.title = "Family Home in Peaceful Pocket"
        sample_raw_house.description = "Lovely solid family home close to schools and parklands."

        result = evaluator.evaluate(sample_raw_house)

        assert result.passes_gate is False
        assert any("lacks a verified price guide" in r for r in result.gate_failure_reasons)

    def test_unpriced_genuine_knockdown_candidate_allowed_when_within_benchmark(self, base_config, sample_raw_house):
        """Unpriced listings with explicit knockdown/rebuild keywords and within benchmark land value are allowed."""
        evaluator = PropertyEvaluator(base_config)
        sample_raw_house.address = "18 Original Court"
        sample_raw_house.suburb = "Wantirna South"
        sample_raw_house.land_size_sqm = 750.0  # 750 * 1250 = $937,500 <= $1.1M
        sample_raw_house.price_display = "Auction"
        sample_raw_house.price_min = None
        sample_raw_house.price_max = None
        sample_raw_house.title = "Original 1970s Brick Home - Prime Knockdown Rebuild Opportunity"
        sample_raw_house.description = "Tired original dwelling on prime rectangular land ready to demolish for your luxury dream home STCA."

        result = evaluator.evaluate(sample_raw_house)

        assert result.passes_gate is True
