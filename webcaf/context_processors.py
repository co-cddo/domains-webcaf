import os

from webcaf.webcaf.utils.cookies import get_analytics_preference, get_google_analytics_config


def variable_page_content(request):
    """
    Provide environment-dependent values for rendering pages
    (e.g. header text for the phase banner)
    :param request: current HTTP request
    :return:
    """
    phase = os.getenv("ENVIRONMENT")
    if phase not in ["prod", "staging"]:
        context = {
            "PHASE_CLASS": "govuk-tag--pink",
            "PHASE_HEADER": "Prototype",
            "PHASE_CONTENT": "This is not a full service. It is not production code and you might experience problems.",
        }
    else:
        context = {
            "PHASE_CLASS": "",
            "PHASE_HEADER": "Beta",
            "PHASE_CONTENT": "<div class='govuk-phase-banner__text'>Help us improve this service by <a class='govuk-link' href='https://forms.office.com/e/34eLTYNqnL' target='_blank'>reporting a problem or giving your feedback (opens in new tab)</a>.</div>",
        }

    context["GOOGLE_ANALYTICS_ID"], context["GOOGLE_ANALYTICS_TYPE"] = get_google_analytics_config()

    resolver_match = getattr(request, "resolver_match", None)
    context["GOOGLE_ANALYTICS_PAGE_ID"] = getattr(resolver_match, "view_name", "") or "unmapped-page"
    context["analytics_cookie_preference"] = get_analytics_preference(getattr(request, "COOKIES", {}))
    context["show_cookie_banner"] = (
        request is not None
        and bool(context["GOOGLE_ANALYTICS_ID"])
        and context["analytics_cookie_preference"] is None
        and getattr(resolver_match, "view_name", "") != "cookies"
    )

    return context
