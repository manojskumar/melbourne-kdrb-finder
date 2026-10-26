"""Ingestion module for retrieving property listings across South East Melbourne."""

import os
import re
import json
import logging
from typing import List, Dict, Any, Optional
import requests
from src.models import RawListing

logger = logging.getLogger(__name__)


class DomainFetcher:
    """Fetches and normalizes listings from Domain Developer API or live public Domain.com.au web feeds."""

    def __init__(self, api_key: Optional[str] = None, allow_sample_fallback: Optional[bool] = None):
        self.api_key = api_key or os.getenv("DOMAIN_API_KEY")
        self.base_url = "https://api.domain.com.au/v1"
        if allow_sample_fallback is not None:
            self.allow_sample_fallback = bool(allow_sample_fallback)
        else:
            env_sample = os.getenv("KDRB_ALLOW_SAMPLE_FEED") or os.getenv("KDRB_FORCE_SAMPLE_FEED") or ""
            self.allow_sample_fallback = env_sample.strip().lower() in ("1", "true", "yes")

    def fetch_suburb_listings(
        self,
        suburb: str,
        postcode: str,
        property_types: List[str],
        min_price: float,
        max_price: float,
        min_land_size: float = 650.0,
        allow_sample_fallback: Optional[bool] = None,
    ) -> List[RawListing]:
        """Queries Domain API or live public Domain.com.au suburb feed for active listings."""
        use_sample_fallback = (
            self.allow_sample_fallback if allow_sample_fallback is None else bool(allow_sample_fallback)
        )
        if self.api_key:
            endpoint = f"{self.base_url}/listings/residential/_search"
            headers = {
                "X-Api-Key": self.api_key,
                "Content-Type": "application/json",
            }

            # Map types to Domain schema: "House", "VacantLand"
            domain_types = []
            if "house" in property_types:
                domain_types.append("House")
            if "land" in property_types:
                domain_types.append("VacantLand")

            payload = {
                "listingType": "Sale",
                "propertyTypes": domain_types,
                "minPrice": int(min_price),
                "maxPrice": int(max_price),
                "minLandArea": int(min_land_size),
                "locations": [
                    {
                        "state": "VIC",
                        "suburb": suburb,
                        "postCode": postcode,
                        "includeSurroundingSuburbs": False,
                    }
                ],
                "pageSize": 50,
            }

            try:
                resp = requests.post(endpoint, json=payload, headers=headers, timeout=15)
                if resp.status_code == 200:
                    data = resp.json()
                    listings = []
                    for item in data:
                        parsed = self._normalize_domain_listing(item, suburb, postcode)
                        if parsed:
                            listings.append(parsed)
                    return listings
                else:
                    logger.error(
                        f"Domain API returned {resp.status_code}: {resp.text}. Attempting live public web feed."
                    )
            except Exception as e:
                logger.error(f"Error querying Domain API for {suburb}: {e}. Attempting live public web feed.")

        # Try live public Domain.com.au suburb search feed (__NEXT_DATA__ extraction)
        live_web_listings = self._fetch_public_domain_web_listings(
            suburb=suburb,
            postcode=postcode,
            property_types=property_types,
            min_price=min_price,
            max_price=max_price,
            min_land_size=min_land_size,
        )
        if live_web_listings is not None:
            return live_web_listings

        if use_sample_fallback:
            logger.warning(
                f"Live Domain feed unreachable for {suburb} ({postcode}). Falling back to offline demo sample catalog (explicit demo mode)."
            )
            return self._generate_sample_listings(suburb, postcode, min_price, max_price, min_land_size)

        logger.error(
            f"Live Domain feed unreachable for {suburb} ({postcode}) and synthetic sample fallback is disabled. Returning 0 listings."
        )
        return []

    def _fetch_public_domain_web_listings(
        self,
        suburb: str,
        postcode: str,
        property_types: List[str],
        min_price: float,
        max_price: float,
        min_land_size: float = 650.0,
    ) -> Optional[List[RawListing]]:
        """Scrapes real, currently on-market listings from Domain.com.au's public Next.js suburb feed."""
        if os.getenv("KDRB_FORCE_SAMPLE_FEED", "").strip().lower() in ("1", "true", "yes"):
            return None

        suburb_slug = re.sub(r"\s+", "-", suburb.strip().lower())
        ptypes = []
        if "house" in property_types:
            ptypes.append("house")
        if "land" in property_types:
            ptypes.append("vacant-land")
        ptype_str = ",".join(ptypes) if ptypes else "house,vacant-land"

        url = (
            f"https://www.domain.com.au/sale/{suburb_slug}-vic-{postcode}/"
            f"?ptype={ptype_str}&price={int(min_price)}-{int(max_price)}"
            f"&landsize={int(min_land_size)}-any&excludeunderoffer=1&ssubs=0"
        )
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-AU,en;q=0.9",
            "Sec-Ch-Ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"macOS"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }

        try:
            resp = requests.get(url, headers=headers, timeout=12)
            if resp.status_code != 200:
                logger.warning(f"Public Domain web feed returned HTTP {resp.status_code} for {suburb}.")
                return None

            match = re.search(
                r'<script\s+id="__NEXT_DATA__"\s+type="application/json"[^>]*>([\s\S]*?)</script>',
                resp.text,
                re.IGNORECASE,
            )
            if not match:
                logger.warning(f"Could not locate __NEXT_DATA__ payload on Domain public page for {suburb}.")
                return None

            next_data = json.loads(match.group(1))
            page_props = next_data.get("props", {}).get("pageProps", {})
            comp_props = page_props.get("componentProps") or page_props
            listings_map = comp_props.get("listingsMap")
            if not isinstance(listings_map, dict):
                return None

            results: List[RawListing] = []
            detail_fetches = 0
            for _, item in listings_map.items():
                parsed = self._normalize_public_web_listing(
                    item=item,
                    suburb=suburb,
                    postcode=postcode,
                    min_price=min_price,
                    max_price=max_price,
                    min_land_size=min_land_size,
                    headers=headers if detail_fetches < 8 else None,
                )
                if parsed:
                    if headers and detail_fetches < 8:
                        detail_fetches += 1
                    results.append(parsed)

            logger.info(f"Extracted {len(results)} live on-market listings from Domain web feed for {suburb}.")
            return results
        except Exception as e:
            logger.debug(f"Public Domain web fetch unavailable for {suburb}: {e}")
            return None

    def _fetch_public_listing_detail_text(
        self, listing_url: str, headers: Dict[str, str]
    ) -> tuple:
        """Fetches full headline and description from a Domain listing detail page when missing on search card."""
        try:
            resp = requests.get(listing_url, headers=headers, timeout=6)
            if resp.status_code != 200:
                return None, None
            match = re.search(
                r'<script\s+id="__NEXT_DATA__"\s+type="application/json"[^>]*>([\s\S]*?)</script>',
                resp.text,
                re.IGNORECASE,
            )
            if match:
                data = json.loads(match.group(1))
                page_props = data.get("props", {}).get("pageProps", {})
                comp = page_props.get("componentProps") or page_props
                headline = comp.get("headline")
                raw_desc = comp.get("description")
                if isinstance(raw_desc, list):
                    desc = " ".join(str(p) for p in raw_desc if p)
                elif isinstance(raw_desc, str):
                    desc = raw_desc
                else:
                    desc = None
                if headline or desc:
                    return headline, desc
        except Exception:
            pass
        return None, None

    def _normalize_public_web_listing(
        self,
        item: Dict[str, Any],
        suburb: str,
        postcode: str,
        min_price: float,
        max_price: float,
        min_land_size: float,
        headers: Optional[Dict[str, str]] = None,
    ) -> Optional[RawListing]:
        """Normalizes an entry from Domain's __NEXT_DATA__ listingsMap into RawListing."""
        try:
            if not isinstance(item, dict):
                return None
            model = item.get("listingModel") or item
            if not isinstance(model, dict):
                return None

            listing_id = str(item.get("id") or model.get("id") or "")
            if not listing_id:
                return None

            addr_obj = model.get("address") or {}
            street = (addr_obj.get("street") or "").strip()
            suburb_str = (addr_obj.get("suburb") or suburb).strip()
            if suburb_str.lower() != suburb.strip().lower():
                # Guard against surrounding suburb bleed-through
                return None
            postcode_str = str(addr_obj.get("postcode") or postcode).strip()
            addr = street if street else f"Address in {suburb}"
            street_num, street_name = self._parse_address_components(addr)

            price_display = str(model.get("price") or "Contact Agent").strip()
            p_min, p_max = self._extract_price_range(price_display)
            if p_min is None and p_max is None:
                # Listing matched Domain's backend SOI price filter [min_price, max_price]
                budget_cap = int(round(max_price / 1.1))
                if "$" not in price_display:
                    price_display = f"{price_display} (SOI Filter Match: ≤${budget_cap:,})"

            features = model.get("features") or {}
            raw_land = features.get("landSize")
            land_size: Optional[float] = None
            if raw_land is not None:
                try:
                    cleaned_land = re.sub(r"[^\d.]", "", str(raw_land))
                    val = float(cleaned_land) if cleaned_land else 0.0
                    if val > 0:
                        land_unit = str(features.get("landUnit") or "m2").lower()
                        if land_unit in ("ha", "hectare", "hectares") and val < 50:
                            val *= 10000.0
                        land_size = val
                except (ValueError, TypeError):
                    land_size = None

            tags = model.get("tags") or {}
            tag_text = str(tags.get("tagText") or "").strip()

            raw_url = str(model.get("url") or f"/{listing_id}").strip()
            listing_url = (
                raw_url
                if raw_url.startswith(("http://", "https://"))
                else f"https://www.domain.com.au{raw_url if raw_url.startswith('/') else '/' + raw_url}"
            )

            raw_type = str(
                features.get("propertyType") or features.get("propertyTypeFormatted") or "house"
            ).lower()
            if any(t in raw_type for t in ["unit", "apartment", "townhouse", "villa", "flat", "studio", "duplex"]):
                prop_type = "townhouse"
            elif "land" in raw_type or "vacant" in raw_type:
                prop_type = "land"
            else:
                prop_type = "house"

            raw_headline = model.get("headline")
            raw_desc = model.get("description") or model.get("summaryDescription")

            combined_initial_status = f"{tag_text} {price_display} {raw_headline or ''}".lower()
            is_initially_available = not any(
                term in combined_initial_status
                for term in ["under offer", "under contract", "deposit taken", "sold", "withdrawn"]
            )

            # Enrich from detail page when search card lacks headline & description
            if not raw_headline and not raw_desc and headers and is_initially_available and prop_type in ("house", "land"):
                det_headline, det_desc = self._fetch_public_listing_detail_text(listing_url, headers)
                if det_headline:
                    raw_headline = det_headline
                if det_desc:
                    raw_desc = det_desc

            headline = str(raw_headline or tag_text or f"Active Listing in {suburb}").strip()
            desc = str(raw_desc or headline)

            if not land_size:
                land_size = self._extract_land_size_from_text(f"{headline} {desc}")

            frontage, depth, is_rect, is_frontage_est = self._extract_dimensions(f"{headline} {desc}", land_size)
            facing_dir = self._extract_facing_direction(f"{headline} {desc}")

            combined_status_text = f"{tag_text} {price_display} {headline}".lower()
            status = "Available"
            if any(
                term in combined_status_text
                for term in ["under offer", "under contract", "deposit taken", "sold", "withdrawn"]
            ):
                status = "Under Offer"

            if "auction" in combined_status_text:
                sale_method = "Auction"
            elif "expression" in combined_status_text or "eoi" in combined_status_text:
                sale_method = "Expressions of Interest"
            else:
                sale_method = "Private Sale"

            branding = model.get("branding") or {}
            agency = str(branding.get("agencyName") or "Local Real Estate").strip()

            images = model.get("images") or model.get("media") or []
            photo_url = "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=800&q=80"
            if isinstance(images, list) and images:
                first_img = images[0]
                if isinstance(first_img, str) and first_img.startswith(("http://", "https://")):
                    photo_url = first_img
                elif isinstance(first_img, dict) and str(first_img.get("url") or "").startswith(("http://", "https://")):
                    photo_url = str(first_img["url"])

            return RawListing(
                id=listing_id,
                title=headline,
                address=addr,
                street_number=street_num,
                street_name=street_name,
                suburb=suburb,
                postcode=postcode_str,
                price_display=price_display,
                price_min=p_min,
                price_max=p_max,
                land_size_sqm=land_size,
                estimated_frontage=frontage,
                estimated_depth=depth,
                is_frontage_estimated=is_frontage_est,
                is_rectangular=is_rect,
                facing_direction=facing_dir,
                property_type=prop_type,
                sale_method=sale_method,
                status=status,
                agency_name=agency,
                listing_url=listing_url,
                photo_url=photo_url,
                description=desc,
                listed_date=tag_text or "Active Listing",
            )
        except Exception as e:
            logger.warning(f"Failed to normalize public Domain web listing: {e}")
            return None

    def _normalize_domain_listing(
        self, raw: Dict[str, Any], suburb: str, postcode: str
    ) -> Optional[RawListing]:
        """Parses a Domain listing object into RawListing."""
        try:
            prop = raw.get("listing", raw) or {}
            listing_id = str(prop.get("id") or "")
            prop_details = prop.get("propertyDetails") or {}
            addr = prop_details.get("displayableAddress") or f"Address in {suburb}"

            # Parse street number & name
            street_num, street_name = self._parse_address_components(addr)

            # Price extraction (guarded against null JSON fields)
            price_details = prop.get("priceDetails") or {}
            price_display = price_details.get("displayPrice") or "Contact Agent"
            p_min, p_max = self._extract_price_range(price_display)

            # Fallback to structured price fields if text guide unparseable
            if p_min is None and p_max is None:
                structured_from = price_details.get("priceFrom") or price_details.get("price")
                structured_to = price_details.get("priceTo") or price_details.get("price") or structured_from
                if structured_from is not None:
                    p_min = float(structured_from)
                    p_max = float(structured_to)
                    # Statement of Information (SOI) Price Revelation
                    # If displayPrice had no parseable price, reveal the agent's internal guide
                    if "$" not in price_display:
                        if p_min == p_max:
                            price_display = f"{price_display} (Guide: ${int(p_min):,})"
                        else:
                            price_display = f"{price_display} (Guide: ${int(p_min):,} - ${int(p_max):,})"

            # Land size
            land_size = prop_details.get("landArea")
            desc = prop.get("summaryDescription") or prop.get("description") or ""
            if not land_size:
                land_size = self._extract_land_size_from_text(desc)

            # Dimensions & Shape
            frontage, depth, is_rect, is_frontage_est = self._extract_dimensions(desc, land_size)
            headline = prop.get("headline") or f"Prime Site in {suburb}"
            facing_dir = self._extract_facing_direction(f"{headline} {desc}")

            # Property type
            raw_type = (prop_details.get("propertyType") or "").lower()
            prop_type = "land" if "land" in raw_type else "house"

            # Sale method
            raw_method = (prop.get("saleMode") or "").lower()
            if "auction" in raw_method or "auction" in price_display.lower():
                sale_method = "Auction"
            elif "expression" in raw_method or "eoi" in price_display.lower():
                sale_method = "Expressions of Interest"
            else:
                sale_method = "Private Sale"

            # Status check
            status_raw = (prop.get("status") or "available").lower()
            status = "Available"
            if any(term in status_raw or term in desc.lower() for term in ["under offer", "under contract", "deposit taken", "sold"]):
                status = "Under Offer"

            # Agency
            advertiser = prop.get("advertiser") or {}
            agency = advertiser.get("name") or "Local Real Estate"

            # Photos
            media = prop.get("media") or []
            photo_url = "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=800&q=80"
            for m in media:
                if isinstance(m, dict) and m.get("category") == "Image" and m.get("url"):
                    photo_url = m.get("url")
                    break

            url = f"https://www.domain.com.au/{listing_id}"

            return RawListing(
                id=listing_id,
                title=headline,
                address=addr,
                street_number=street_num,
                street_name=street_name,
                suburb=suburb,
                postcode=postcode,
                price_display=price_display,
                price_min=p_min,
                price_max=p_max,
                land_size_sqm=land_size,
                estimated_frontage=frontage,
                estimated_depth=depth,
                is_frontage_estimated=is_frontage_est,
                is_rectangular=is_rect,
                facing_direction=facing_dir,
                property_type=prop_type,
                sale_method=sale_method,
                status=status,
                agency_name=agency,
                listing_url=url,
                photo_url=photo_url,
                description=desc,
                listed_date=prop.get("dateListed") or "Recent",
            )
        except Exception as e:
            logger.warning(f"Failed to normalize Domain listing: {e}")
            return None

    def _parse_address_components(self, address: str):
        # Match "Lot 102", "Unit 4", or standard "18", "8A", "2/14"
        match = re.match(r"^(?:(Lot\s+\d+|Unit\s+\d+|\d+[\w\-\/]*))\s+(.+?)(?:,\s*.*)?$", address.strip(), re.IGNORECASE)
        if match:
            return match.group(1), match.group(2)
        return None, address

    def _extract_price_range(self, price_str: Optional[str]):
        if not price_str:
            return None, None
        # Strip time expressions (e.g., "11am", "2:30pm") and ordinal dates (e.g., "14th", "2nd")
        cleaned = re.sub(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b", "", price_str, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b\d{1,2}(?:st|nd|rd|th)\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = cleaned.replace(",", "").replace("$", "")
        # Match range e.g. 950000 - 1050000 or 950k - 1.05m
        matches = re.findall(r"(\d+(?:\.\d+)?)\s*(k|m|million)?", cleaned, re.IGNORECASE)
        nums = []
        for val_str, unit in matches:
            val = float(val_str)
            u = unit.lower()
            if u == "k":
                val *= 1000
            elif u in ["m", "million"] or (val < 100 and "." in val_str):
                val *= 1000000
            elif 100 <= val < 5000:
                val *= 1000
            elif val < 100:
                # Ignore bare small integers (e.g., calendar dates like "28 Oct")
                continue
            nums.append(val)

        if len(nums) >= 2:
            return min(nums[:2]), max(nums[:2])
        elif len(nums) == 1:
            return nums[0], nums[0]
        return None, None

    def _extract_land_size_from_text(self, text: Optional[str]) -> Optional[float]:
        if not text:
            return None
        match = re.search(r"(\d{3,4}(?:\.\d+)?)\s*(?:sqm|sq\s*m|m2|m²)", text, re.IGNORECASE)
        if match:
            return float(match.group(1))
        return None

    def _extract_dimensions(self, text: Optional[str], land_size: Optional[float]):
        text = text or ""
        frontage = None
        depth = None
        is_rect = True
        is_frontage_estimated = False

        # Search for frontage e.g. "17.5m frontage", "width: 18m"
        f_match = re.search(r"(\d{1,2}(?:\.\d+)?)\s*m(?:eter)?s?\s*(?:frontage|width|wide)", text, re.IGNORECASE)
        if f_match:
            frontage = float(f_match.group(1))
            is_frontage_estimated = False

        # Search for depth e.g. "42m depth", "length of 40m"
        d_match = re.search(r"(\d{2}(?:\.\d+)?)\s*m(?:eter)?s?\s*(?:depth|length|deep)", text, re.IGNORECASE)
        if d_match:
            depth = float(d_match.group(1))

        # Estimate if missing but land size known
        if land_size and not frontage and not depth:
            # Assume typical 1:2.4 Melbourne suburban aspect ratio
            frontage = round((land_size / 2.4) ** 0.5, 1)
            depth = round(land_size / frontage, 1)
            is_frontage_estimated = True

        # Check for irregular lot terms
        if any(term in text.lower() for term in ["irregular", "battle-axe", "battleaxe", "triangular", "wedge"]):
            is_rect = False

        return frontage, depth, is_rect, is_frontage_estimated

    def _extract_facing_direction(self, text: Optional[str]) -> Optional[str]:
        """Detects street frontage / entrance or rear yard facing orientation from listing text."""
        if not text:
            return None
        patterns = [
            (
                r"(?:north(?:-|\s+)?facing\s+rear|northerly\s+rear|north(?:-|\s+)?facing\s+(?:backyard|garden|courtyard|open\s+space)|rear\s+(?:yard\s+|garden\s+)?faces?\s+north)",
                "North Rear",
            ),
            (
                r"(?:north(?:-|\s+)?facing|facing\s+(?:the\s+)?north|northerly\s+(?:aspect|orientation|frontage))",
                "North",
            ),
            (
                r"(?:east(?:-|\s+)?facing|facing\s+(?:the\s+)?east|easterly\s+(?:aspect|orientation|frontage))",
                "East",
            ),
            (
                r"(?:west(?:-|\s+)?facing|facing\s+(?:the\s+)?west|westerly\s+(?:aspect|orientation|frontage))",
                "West",
            ),
            (
                r"(?:south(?:-|\s+)?facing|facing\s+(?:the\s+)?south|southerly\s+(?:aspect|orientation|frontage))",
                "South",
            ),
        ]
        for pattern, direction in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return direction
        return None

    def _generate_sample_listings(
        self, suburb: str, postcode: str, min_price: float, max_price: float, min_land_size: float = 650.0
    ) -> List[RawListing]:
        """Provides realistic South East Melbourne KDRB & Vacant Lot listings for dry-runs."""
        sample_catalog = {
            "Wantirna South": [
                RawListing(
                    id="ws-101",
                    title="Original Brick Home on Prime Rectangular Allotment - Harcrest Pocket",
                    address="18 Sovereign Way",
                    street_number="18",
                    street_name="Sovereign Way",
                    suburb="Wantirna South",
                    postcode="3152",
                    price_display="$980,000 - $1,050,000",
                    price_min=980000,
                    price_max=1050000,
                    land_size_sqm=765.0,
                    estimated_frontage=17.8,
                    estimated_depth=43.0,
                    is_frontage_estimated=False,
                    is_rectangular=True,
                    facing_direction="North",
                    property_type="house",
                    sale_method="Private Sale",
                    status="Available",
                    agency_name="Barry Plant Wantirna",
                    listing_url="https://www.domain.com.au/sample-ws-101",
                    photo_url="https://images.unsplash.com/photo-1600585154340-be6161a56a0c?auto=format&fit=crop&w=800&q=80",
                    description="Exceptional knockdown opportunity in the coveted Harcrest Estate vicinity. Set in a quiet court surrounded by luxury double storey residences. Wide 17.8m frontage and 43m depth. Flat regular rectangular block.",
                    listed_date="Yesterday",
                ),
                RawListing(
                    id="ws-102",
                    title="Rare Vacant Titled Land - Ready to Build Your Dream French Provincial",
                    address="8 Cathies Lane",
                    street_number="8",
                    street_name="Cathies Lane",
                    suburb="Wantirna South",
                    postcode="3152",
                    price_display="$1,050,000",
                    price_min=1050000,
                    price_max=1050000,
                    land_size_sqm=720.0,
                    estimated_frontage=18.0,
                    estimated_depth=40.0,
                    is_frontage_estimated=False,
                    is_rectangular=True,
                    facing_direction="North",
                    property_type="land",
                    sale_method="Private Sale",
                    status="Available",
                    agency_name="Ray White Wantirna",
                    listing_url="https://www.domain.com.au/sample-ws-102",
                    photo_url="https://images.unsplash.com/photo-1500382017468-9049fed747ef?auto=format&fit=crop&w=800&q=80",
                    description="Vacant cleared allotment ready for immediate building permits. Ideal for Metricon Nouvelle or Vantage designs. Walking distance to The Knox School and Waverley Christian College.",
                    listed_date="2 days ago",
                ),
            ],
            "Glen Waverley": [
                RawListing(
                    id="gw-201",
                    title="Prime Knockdown Allotment in Highvale Zone",
                    address="42 Highvale Road",
                    street_number="42",
                    street_name="Highvale Road",
                    suburb="Glen Waverley",
                    postcode="3150",
                    price_display="$1,120,000 - $1,180,000",
                    price_min=1120000,
                    price_max=1180000,
                    land_size_sqm=685.0,
                    estimated_frontage=16.8,
                    estimated_depth=40.8,
                    is_frontage_estimated=False,
                    is_rectangular=True,
                    facing_direction="East",
                    property_type="house",
                    sale_method="Auction",
                    status="Available",
                    agency_name="JRW Property International",
                    listing_url="https://www.domain.com.au/sample-gw-201",
                    photo_url="https://images.unsplash.com/photo-1580587771525-78b9dba3b914?auto=format&fit=crop&w=800&q=80",
                    description="Rare entry into Glen Waverley! 685sqm flat land holding. Live in or demolish to construct a brand new luxury residence. Near Wesley College and Glen Waverley Secondary College.",
                    listed_date="Today",
                )
            ],
            "Wheelers Hill": [
                RawListing(
                    id="wh-301",
                    title="Expansive 810sqm Golden Mile Pocket Allotment",
                    address="15 Jells Road",
                    street_number="15",
                    street_name="Jells Road",
                    suburb="Wheelers Hill",
                    postcode="3150",
                    price_display="$1,080,000 - $1,150,000",
                    price_min=1080000,
                    price_max=1150000,
                    land_size_sqm=810.0,
                    estimated_frontage=19.5,
                    estimated_depth=41.5,
                    is_frontage_estimated=False,
                    is_rectangular=True,
                    facing_direction="North",
                    property_type="house",
                    sale_method="Private Sale",
                    status="Available",
                    agency_name="Buxton Wheelers Hill",
                    listing_url="https://www.domain.com.au/sample-wh-301",
                    photo_url="https://images.unsplash.com/photo-1512917774080-9991f1c4c750?auto=format&fit=crop&w=800&q=80",
                    description="Superb elevated position with views towards Dandenong Ranges. Moments to Caulfield Grammar and Jells Park. Huge 19.5m frontage easily accommodates grand dual-living mansion footprints.",
                    listed_date="3 days ago",
                )
            ],
            "Rowville": [
                RawListing(
                    id="row-401",
                    title="Flat 790sqm Corner Allotment in Sovereign Crest Estate",
                    address="22 Sovereign Crest Boulevard",
                    street_number="22",
                    street_name="Sovereign Crest Boulevard",
                    suburb="Rowville",
                    postcode="3178",
                    price_display="$920,000 - $980,000",
                    price_min=920000,
                    price_max=980000,
                    land_size_sqm=790.0,
                    estimated_frontage=20.0,
                    estimated_depth=39.5,
                    is_frontage_estimated=False,
                    is_rectangular=True,
                    facing_direction="North",
                    property_type="house",
                    sale_method="Private Sale",
                    status="Available",
                    agency_name="Barry Plant Rowville",
                    listing_url="https://www.domain.com.au/sample-row-401",
                    photo_url="https://images.unsplash.com/photo-1568605114967-8130f3a36994?auto=format&fit=crop&w=800&q=80",
                    description="Positioned in Rowville's most prestigious Sovereign Crest Estate. Wide 20m frontage surrounded by modern multi-million dollar double storey homes. Perfect knockdown candidate.",
                    listed_date="Today",
                )
            ],
            "Wantirna": [
                RawListing(
                    id="wan-501",
                    title="Classic Brick Home Near Templeton Primary - 710sqm",
                    address="7 Templeton Street",
                    street_number="7",
                    street_name="Templeton Street",
                    suburb="Wantirna",
                    postcode="3152",
                    price_display="$940,000 - $1,010,000",
                    price_min=940000,
                    price_max=1010000,
                    land_size_sqm=710.0,
                    estimated_frontage=17.0,
                    estimated_depth=41.7,
                    is_frontage_estimated=False,
                    is_rectangular=True,
                    facing_direction="South",
                    property_type="house",
                    sale_method="Private Sale",
                    status="Available",
                    agency_name="Harcourts Wantirna",
                    listing_url="https://www.domain.com.au/sample-wan-501",
                    photo_url="https://images.unsplash.com/photo-1570129477492-45c003edd2be?auto=format&fit=crop&w=800&q=80",
                    description="Convenient location in the Templeton school precinct. Established 1970s brick residence with quiet single level neighbours on the west boundary. Great rectangular site.",
                    listed_date="Yesterday",
                )
            ],
            "Lysterfield": [
                RawListing(
                    id="lys-601",
                    title="Prestigious Carrington Estate - 850sqm Rectangular Allotment",
                    address="14 Carrington Drive",
                    street_number="14",
                    street_name="Carrington Drive",
                    suburb="Lysterfield",
                    postcode="3156",
                    price_display="$1,050,000 - $1,120,000",
                    price_min=1050000,
                    price_max=1120000,
                    land_size_sqm=850.0,
                    estimated_frontage=21.0,
                    estimated_depth=40.5,
                    is_frontage_estimated=False,
                    is_rectangular=True,
                    facing_direction="North",
                    property_type="land",
                    sale_method="Private Sale",
                    status="Available",
                    agency_name="Chandler & Co Real Estate",
                    listing_url="https://www.domain.com.au/sample-lys-601",
                    photo_url="https://images.unsplash.com/photo-1513694203232-719a280e022f?auto=format&fit=crop&w=800&q=80",
                    description="One of the final vacant parcels in the renowned Carrington Estate. Exceptional 21m frontage and 850sqm area, surrounded by palatial French Provincial and contemporary estates.",
                    listed_date="Today",
                )
            ],
        }

        results = sample_catalog.get(suburb, [])
        return [r for r in results if (r.price_min or 0) <= max_price and (r.land_size_sqm or 0) >= min_land_size]
