import os
import re
from collections.abc import Mapping


def get_analytics_preference(cookies: Mapping[str, str]) -> str | None:
    """Only an explicit, complete preference counts as a saved choice."""
    preference = cookies.get("cookies_accepted")
    if cookies.get("cookies_preference_set") == "true" and preference in ("true", "false"):
        return preference
    return None


def get_google_analytics_config() -> tuple[str, str]:
    """Return the validated tag ID and type, or empty strings when disabled."""
    tag_id = os.getenv("GOOGLE_ANALYTICS_ID", "").strip()
    if re.fullmatch(r"G-[A-Z0-9]{10}", tag_id, flags=re.ASCII | re.IGNORECASE):
        return tag_id.upper(), "ga4"
    if re.fullmatch(r"GTM-[A-Z0-9]+", tag_id, flags=re.ASCII | re.IGNORECASE):
        return tag_id.upper(), "gtm"
    return "", ""
