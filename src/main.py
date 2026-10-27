"""Main orchestration pipeline for Melbourne SE KDRB Property Finder."""

import os
import sys
from pathlib import Path

# Ensure repository root is on sys.path for direct script and module execution
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import json
import argparse
import logging
from datetime import datetime, timezone
from src.fetcher import DomainFetcher
from src.evaluator import PropertyEvaluator
from src.notifier import EmailNotifier
from src.feedback import load_feedback

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("kdrb_scanner")


def _load_dotenv():
    """Loads key=value pairs from .env in REPO_ROOT if present."""
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return
    try:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and val and key not in os.environ:
                os.environ[key] = val
    except Exception as e:
        logger.debug(f"Could not read .env file: {e}")


_load_dotenv()


def _resolve_filepath(filepath: str) -> str:
    """Resolves relative filepaths against os.getcwd() first, falling back to REPO_ROOT."""
    if os.path.isabs(filepath):
        return filepath
    cwd_candidate = os.path.join(os.getcwd(), filepath)
    if os.path.exists(cwd_candidate) or os.access(os.getcwd(), os.W_OK):
        return cwd_candidate
    return str(REPO_ROOT / filepath)


def load_json(filepath: str, default=None):
    resolved = _resolve_filepath(filepath)
    if os.path.exists(resolved):
        try:
            with open(resolved, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read {resolved}: {e}")
    return default if default is not None else {}


def save_json(filepath: str, data):
    """Atomically persists JSON data to prevent file corruption upon interruption."""
    resolved = _resolve_filepath(filepath)
    tmp_path = f"{resolved}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, resolved)
    except Exception as e:
        logger.error(f"Failed to save {resolved}: {e}")
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def run_pipeline(
    config_path: str = "config.json",
    state_path: str = "seen_listings.json",
    feedback_path: str = "property_feedback.json",
    is_test: bool = False,
    is_adhoc: bool = False,
    config_override: dict = None,
    allow_sample_fallback: bool = None,
):
    """Executes the full KDRB ingestion, evaluation, notification, and persistence pipeline."""
    logger.info("Initializing Melbourne SE KDRB Scanner pipeline...")
    if is_adhoc:
        logger.info("Executing AD-HOC on-demand scheduler run (bypassing daily silence suppression)...")

    config = config_override if isinstance(config_override, dict) and config_override else load_json(config_path)
    if not config:
        logger.error(f"Configuration file {config_path} could not be loaded. Exiting.")
        return {
            "status": "error",
            "message": f"Configuration file {config_path} could not be loaded.",
            "adhoc": is_adhoc,
            "qualified_count": 0,
            "brand_new_count": 0,
            "dispatched_count": 0,
            "dispatched": False,
        }

    seen_db = load_json(state_path, default={})
    initial_seen_ids = set(seen_db.keys())

    feedback_store = load_feedback(feedback_path)
    recipient = os.getenv("RECIPIENT_EMAIL") or config.get("recipient_email") or ""
    fetcher = DomainFetcher(allow_sample_fallback=allow_sample_fallback)
    evaluator = PropertyEvaluator(config, feedback_store=feedback_store)
    notifier = EmailNotifier(recipient_email=recipient)

    suburbs = config.get("suburbs", [])
    prop_types = config.get("property_types", ["house", "land"])
    min_price = float(config.get("min_price", 500000))
    max_price = float(config.get("max_price", 1100000))
    min_land_size = float(config.get("min_land_size", 650))
    alert_mode = config.get("alert_mode", "listing")

    all_raw_listings = []

    # 1. Ingestion Phase
    logger.info(f"Scanning {len(suburbs)} prioritized South East Melbourne suburbs...")
    for sub in suburbs:
        name = sub["name"]
        postcode = sub["postcode"]
        listings = fetcher.fetch_suburb_listings(
            suburb=name,
            postcode=postcode,
            property_types=prop_types,
            min_price=min_price,
            max_price=max_price * 1.1,
            min_land_size=min_land_size,
        )
        logger.info(f"Retrieved {len(listings)} raw candidates from {name} ({postcode}).")
        all_raw_listings.extend(listings)

    # In-run deduplication by listing ID and normalized street address across feeds/suburbs
    all_raw_listings = DomainFetcher._deduplicate_listings(all_raw_listings)

    # 2. Evaluation & 100% Precision Gatekeeper Phase
    logger.info(f"Evaluating {len(all_raw_listings)} unique raw listings against strict criteria...")
    qualified_properties = []
    brand_new_count = 0

    for raw in all_raw_listings:
        evaluated = evaluator.evaluate(raw)
        if evaluated.passes_gate:
            qualified_properties.append(evaluated)
            is_synthetic_sample = "domain.com.au/sample-" in (raw.listing_url or "")
            if raw.id not in initial_seen_ids and not is_synthetic_sample:
                brand_new_count += 1
                seen_db[raw.id] = {
                    "first_seen": datetime.now(timezone.utc).isoformat(),
                    "address": raw.address,
                    "suburb": raw.suburb,
                    "price": raw.price_display,
                    "land_size": raw.land_size_sqm,
                }
        else:
            logger.debug(f"Dropped {raw.address}: {evaluated.gate_failure_reasons}")

    logger.info(
        f"Evaluation complete. {len(qualified_properties)} properties passed 100% precision gate ({brand_new_count} brand new)."
    )

    # Sort properties by Confidence Score descending
    qualified_properties.sort(key=lambda p: p.confidence_score, reverse=True)

    # 3. Notification Phase
    if is_adhoc:
        # Ad-hoc on-demand run dispatches all active qualified stock immediately
        dispatch_list = qualified_properties
    elif alert_mode in ["heartbeat", "silence"]:
        # Scheduled run only dispatches properties that were NOT seen before this run,
        # EXCEPT shortlisted properties which MUST continue to appear in ongoing alert emails!
        dispatch_list = [
            p for p in qualified_properties
            if (p.listing.id not in initial_seen_ids or p.is_shortlisted)
        ]
    else:  # "listing" mode - dispatch all active stock matching criteria
        dispatch_list = qualified_properties

    logger.info(
        f"Dispatching alerts in '{alert_mode}' mode (adhoc={is_adhoc}) for {len(dispatch_list)} properties..."
    )
    if is_adhoc:
        success = notifier.dispatch_alert(
            properties=dispatch_list,
            alert_mode=alert_mode,
            is_test_run=is_test,
            is_adhoc_run=True,
        )
    else:
        success = notifier.dispatch_alert(
            properties=dispatch_list,
            alert_mode=alert_mode,
            is_test_run=is_test,
        )

    # 4. State Persistence Phase
    if not is_test and success:
        save_json(state_path, seen_db)
        logger.info(f"Updated seen listings state saved to {state_path}.")

    if success:
        logger.info("Melbourne SE KDRB Scanner run finished successfully.")
    else:
        logger.error(f"Melbourne SE KDRB Scanner run completed with email dispatch failure: {getattr(notifier, 'last_error', 'Unknown error')}")

    return {
        "status": "success" if success else "dispatch_failed",
        "adhoc": is_adhoc,
        "total_raw": len(all_raw_listings),
        "qualified_count": len(qualified_properties),
        "brand_new_count": brand_new_count,
        "dispatched_count": len(dispatch_list),
        "dispatched": success,
        "email_sent_via_resend": getattr(notifier, "sent_via_resend", False),
        "email_error": getattr(notifier, "last_error", None),
        "is_sample_feed": any(
            "domain.com.au/sample-" in (p.listing.listing_url or "") for p in qualified_properties
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="Melbourne SE KDRB Property Alert Scanner")
    parser.add_argument("--config", default="config.json", help="Path to configuration file")
    parser.add_argument("--state", default="seen_listings.json", help="Path to seen listings database")
    parser.add_argument("--feedback", default="property_feedback.json", help="Path to user feedback store")
    parser.add_argument("--test", action="store_true", help="Run in test mode without committing state")
    parser.add_argument(
        "--adhoc",
        action="store_true",
        help="Run scheduler ad-hoc now (on-demand override bypassing daily silence suppression)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Explicitly allow synthetic sample listings fallback if live feeds are unreachable",
    )
    args = parser.parse_args()

    is_adhoc = args.adhoc or os.getenv("ADHOC_RUN", "").strip().lower() in ("1", "true", "yes")
    kwargs = {
        "config_path": args.config,
        "state_path": args.state,
        "feedback_path": args.feedback,
        "is_test": args.test,
        "is_adhoc": is_adhoc,
    }
    if args.demo:
        kwargs["allow_sample_fallback"] = True
    result = run_pipeline(**kwargs)
    if os.getenv("GITHUB_ACTIONS", "").strip().lower() == "true" and result.get("status") != "success":
        logger.error(
            f"Exiting with code 1 in GitHub Actions due to pipeline error: {result.get('email_error') or result.get('message')}"
        )
        sys.exit(1)
    return result


if __name__ == "__main__":
    main()
