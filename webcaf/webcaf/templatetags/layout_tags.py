from django import template
from django.conf import settings
from django.urls import reverse

from webcaf.webcaf.utils.navigation import navigation_items_for
from webcaf.webcaf.utils.session import SessionUtil

register = template.Library()

# The name of the service, shown in the header of every page.
SERVICE_NAME = "Assess and manage your council's cyber resilience"


@register.simple_tag()
def service_name() -> str:
    """
    The service name for the header.

    A tag rather than a context processor, so it also works on pages rendered
    without a request, such as the 500 error page.
    """
    return SERVICE_NAME


@register.simple_tag(takes_context=True)
def signed_in_identity(context) -> dict[str, str]:
    """
    The signed-in person's name and the organisation they are working in.

    The organisation comes from the active user profile, the same one the rest
    of the application uses, so a person with profiles in several
    organisations sees the one they have selected. Returns an empty dict when
    nobody is signed in or the page has no request (the 500 error page).
    """
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    profile = SessionUtil.resolve_current_user_profile(request)
    return {
        "name": user.get_full_name().strip() or user.email or user.get_username(),
        "organisation": profile.organisation.name if profile else "",
    }


@register.simple_tag(takes_context=True)
def navigation_items(context) -> list[dict[str, object]]:
    """
    The navigation sections the signed-in person may see, each with its link
    and whether it is the section being shown.
    """
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return []

    current_view_name = getattr(getattr(request, "resolver_match", None), "view_name", None)
    return [
        {
            "label": item.label,
            "url": reverse(item.url_name),
            "active": item.is_current(current_view_name),
            # GOV.UK Frontend: "page" on the section's own page, "true" on its inner pages.
            "aria_current": "page" if item.is_page(current_view_name) else "true",
        }
        for item in navigation_items_for(SessionUtil.resolve_current_user_profile(request))
    ]


# The footer links, in order: label, named URL, and the setting that must be
# on for the link to show (None: always shown).
FOOTER_LINKS: tuple[tuple[str, str, str | None], ...] = (
    ("Get help", "help", None),
    ("Cookies", "cookies", None),
    ("Accessibility statement", "accessibility", "FOOTER_ACCESSIBILITY_STATEMENT_ENABLED"),
    ("Privacy notice", "privacy", "FOOTER_PRIVACY_NOTICE_ENABLED"),
)


@register.simple_tag()
def footer_links() -> list[dict[str, str]]:
    """The footer links to show, leaving out any whose feature flag is off."""
    return [
        {"label": label, "url": reverse(url_name)}
        for label, url_name, flag in FOOTER_LINKS
        if flag is None or getattr(settings, flag, False)
    ]
