from collections.abc import Mapping


def get_analytics_preference(cookies: Mapping[str, str]) -> str | None:
    """Only an explicit, complete preference counts as a saved choice."""
    preference = cookies.get("cookies_accepted")
    if cookies.get("cookies_preference_set") == "true" and preference in ("true", "false"):
        return preference
    return None
