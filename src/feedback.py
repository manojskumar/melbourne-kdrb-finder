"""Property feedback storage and preference management for Melbourne KDRB Finder.

Stores user feedback (Like / Shortlist vs Dislike / Remove) persistently in JSON.
Provides normalized address matching to ensure cross-portal and recurring alert consistency.
"""

import os
import re
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger(__name__)

DEFAULT_FEEDBACK_FILE = "property_feedback.json"

# Street suffix canonical mapping for address normalization
STREET_SUFFIX_MAP = {
    "street": "st",
    "road": "rd",
    "avenue": "ave",
    "crescent": "cres",
    "drive": "dr",
    "court": "ct",
    "place": "pl",
    "lane": "lane",
    "way": "way",
    "terrace": "tce",
    "boulevard": "bvd",
    "parade": "pde",
    "close": "cl",
    "circuit": "cct",
    "grove": "gr",
    "highway": "hwy",
}


def normalize_address(address: str, suburb: str = "") -> str:
    """Produces a deterministic, canonical key for a property address and suburb.
    
    Standardizes casing, strips punctuation, normalizes common road suffixes
    (e.g., 'Street' -> 'st', 'Crescent' -> 'cres'), and removes extraneous whitespace.
    """
    if not address:
        return ""

    addr = address.lower().strip()

    # Normalize common road suffix words
    words = addr.split()
    normalized_words = []
    for w in words:
        clean_w = re.sub(r"[^a-z0-9]", "", w)
        if clean_w in STREET_SUFFIX_MAP:
            normalized_words.append(STREET_SUFFIX_MAP[clean_w])
        elif clean_w:
            normalized_words.append(clean_w)

    addr_key = "".join(normalized_words)

    suburb_clean = re.sub(r"[^a-z0-9]", "", (suburb or "").lower().strip())
    if suburb_clean:
        return f"{addr_key}_{suburb_clean}"
    return addr_key


def _get_default_structure() -> Dict[str, Any]:
    return {
        "version": "1.0",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "shortlisted": {},
        "disliked": {},
    }


def load_feedback(path: Optional[str] = None) -> Dict[str, Any]:
    """Loads the feedback store from disk. Returns a valid default structure if file does not exist."""
    filepath = Path(path or os.getenv("FEEDBACK_STORE_PATH") or DEFAULT_FEEDBACK_FILE)
    if not filepath.exists():
        return _get_default_structure()

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, dict):
                logger.warning(f"Feedback store at {filepath} is not a valid JSON object. Resetting.")
                return _get_default_structure()

            # Ensure expected top-level keys
            data.setdefault("version", "1.0")
            data.setdefault("shortlisted", {})
            data.setdefault("disliked", {})
            return data
    except Exception as e:
        logger.error(f"Error reading feedback store from {filepath}: {e}. Returning default.")
        return _get_default_structure()


def save_feedback(data: Dict[str, Any], path: Optional[str] = None) -> bool:
    """Atomically saves the feedback store to disk using a temporary file."""
    filepath = Path(path or os.getenv("FEEDBACK_STORE_PATH") or DEFAULT_FEEDBACK_FILE)
    tmp_path = filepath.with_suffix(f".tmp.{os.getpid()}")

    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    try:
        tmp_path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, filepath)
        return True
    except Exception as e:
        logger.error(f"Failed to atomically write feedback store to {filepath}: {e}")
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        return False


def record_feedback(
    action: str,
    address: str,
    suburb: str = "",
    postcode: str = "",
    listing_id: str = "",
    notes: str = "",
    path: Optional[str] = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """Records user feedback ('like', 'dislike', 'undo') for a property address.
    
    - 'like' (Shortlist): Adds to 'shortlisted', removes from 'disliked'.
    - 'dislike' (Remove): Adds to 'disliked', removes from 'shortlisted'.
    - 'undo' / 'remove': Removes from both 'shortlisted' and 'disliked'.
    
    Returns (success, message, updated_store).
    """
    clean_action = (action or "").lower().strip()
    if clean_action not in ("like", "dislike", "undo", "remove"):
        return False, f"Invalid feedback action: '{action}'. Must be like, dislike, or undo.", {}

    norm_key = normalize_address(address, suburb)
    if not norm_key and not listing_id:
        return False, "Both address and listing_id cannot be blank.", {}

    target_key = norm_key or re.sub(r"[^a-z0-9]", "", listing_id.lower().strip())
    store = load_feedback(path)

    shortlisted = store.setdefault("shortlisted", {})
    disliked = store.setdefault("disliked", {})

    record = {
        "id": listing_id or "",
        "address": address.strip(),
        "suburb": suburb.strip(),
        "postcode": postcode.strip(),
        "normalized_key": target_key,
        "action": clean_action,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "notes": notes.strip(),
    }

    if clean_action == "like":
        # Remove from disliked if present
        disliked.pop(target_key, None)
        if listing_id:
            for k in list(disliked.keys()):
                if disliked[k].get("id") == listing_id:
                    disliked.pop(k, None)

        shortlisted[target_key] = record
        msg = f"Property '{address}, {suburb}' shortlisted successfully. It will remain active in ongoing alerts."

    elif clean_action == "dislike":
        # Remove from shortlisted if present
        shortlisted.pop(target_key, None)
        if listing_id:
            for k in list(shortlisted.keys()):
                if shortlisted[k].get("id") == listing_id:
                    shortlisted.pop(k, None)

        disliked[target_key] = record
        msg = f"Property '{address}, {suburb}' dismissed. It will be excluded from all ongoing alerts."

    else:  # 'undo' or 'remove'
        shortlisted.pop(target_key, None)
        disliked.pop(target_key, None)
        if listing_id:
            for k in list(shortlisted.keys()):
                if shortlisted[k].get("id") == listing_id:
                    shortlisted.pop(k, None)
            for k in list(disliked.keys()):
                if disliked[k].get("id") == listing_id:
                    disliked.pop(k, None)
        msg = f"Feedback for '{address}, {suburb}' cleared."

    saved = save_feedback(store, path)
    return saved, msg, store


def is_disliked(
    address: str = "",
    suburb: str = "",
    listing_id: str = "",
    store: Optional[Dict[str, Any]] = None,
    path: Optional[str] = None,
) -> bool:
    """Checks if a property matches any record in the 'disliked' store."""
    data = store if store is not None else load_feedback(path)
    disliked = data.get("disliked", {})

    norm_key = normalize_address(address, suburb)
    if norm_key and norm_key in disliked:
        return True

    # Secondary check by address alone (without suburb) in case suburb was omitted or slightly different
    addr_only = normalize_address(address, "")
    if addr_only:
        for k in disliked.keys():
            if k == addr_only or k.startswith(f"{addr_only}_"):
                return True

    if listing_id:
        clean_id = listing_id.strip()
        for item in disliked.values():
            if item.get("id") and item.get("id") == clean_id:
                return True

    return False


def is_shortlisted(
    address: str = "",
    suburb: str = "",
    listing_id: str = "",
    store: Optional[Dict[str, Any]] = None,
    path: Optional[str] = None,
) -> bool:
    """Checks if a property matches any record in the 'shortlisted' store."""
    data = store if store is not None else load_feedback(path)
    shortlisted = data.get("shortlisted", {})

    norm_key = normalize_address(address, suburb)
    if norm_key and norm_key in shortlisted:
        return True

    # Secondary check by address alone (without suburb)
    addr_only = normalize_address(address, "")
    if addr_only:
        for k in shortlisted.keys():
            if k == addr_only or k.startswith(f"{addr_only}_"):
                return True

    if listing_id:
        clean_id = listing_id.strip()
        for item in shortlisted.values():
            if item.get("id") and item.get("id") == clean_id:
                return True

    return False
