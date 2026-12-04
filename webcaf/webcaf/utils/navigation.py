from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Optional

from webcaf.webcaf.models import UserProfile
from webcaf.webcaf.utils.permission import PermissionUtil


@dataclass(frozen=True)
class NavigationItem:
    """One section in the signed-in service navigation."""

    label: str
    # The named URL the section opens. To move a section to a new screen,
    # change this name; nothing else in the navigation needs to change.
    url_name: str
    # Decides whether the person may see this section. These are the
    # application's existing permission checks, so no role name appears here.
    is_allowed: Callable[[Optional[UserProfile]], bool]
    # Other named URLs that belong to this section, so it is still marked as
    # the current one on its inner pages. A "*" matches any run of characters,
    # so "tip:*" covers a whole namespace.
    also_current_on: tuple[str, ...] = ()

    def is_page(self, view_name: Optional[str]) -> bool:
        """True on the page the section opens, not on its inner pages."""
        return bool(view_name) and view_name == self.url_name

    def is_current(self, view_name: Optional[str]) -> bool:
        """True anywhere in the section: its own page or one of its inner pages."""
        if not view_name:
            return False
        return self.is_page(view_name) or any(fnmatchcase(view_name, name) for name in self.also_current_on)


def _everyone_signed_in(user_profile: Optional[UserProfile]) -> bool:
    return True


def _allowed_by(check_name: str) -> Callable[[Optional[UserProfile]], bool]:
    """
    Use one of the existing PermissionUtil checks; a person with no profile is refused.

    The check is looked up by name each time, so a change to PermissionUtil
    (or a test that replaces a check) is what the navigation follows.
    """

    def is_allowed(user_profile: Optional[UserProfile]) -> bool:
        return user_profile is not None and bool(getattr(PermissionUtil, check_name)(user_profile))

    return is_allowed


# The sections of the service, in navigation order. Until the new screens are
# built, each opens the existing page that does the same job.
NAVIGATION_ITEMS: tuple[NavigationItem, ...] = (
    # Assessors and reviewers land on the review list, so it is their Dashboard.
    NavigationItem("Dashboard", "my-account", _everyone_signed_in, also_current_on=("review-list",)),
    NavigationItem(
        "Services and systems",
        "view-systems",
        _allowed_by("current_user_can_view_systems"),
        also_current_on=("create-new-system", "edit-system", "create-or-skip-new-system"),
    ),
    NavigationItem(
        "Assessments",
        "view-draft-assessments",
        _allowed_by("current_user_can_view_assessments"),
        also_current_on=(
            "view-submitted-assessment*",
            "create-draft-assessment*",
            "edit-draft-assessment*",
            "objective-confirmation",
            "show-submission-confirmation",
            # The CAF question pages, named by the routers in caf/routers.py.
            "caf*_objective_*",
            "caf*_principle_*",
            "caf*_indicators_*",
            "caf*_confirmation_*",
        ),
    ),
    NavigationItem(
        "Improvement plan",
        "tip:list",
        _allowed_by("current_user_can_view_tips"),
        also_current_on=("tip:*",),
    ),
    NavigationItem(
        "People",
        "view-profiles",
        _allowed_by("current_user_can_view_users"),
        also_current_on=("create-new-profile", "edit-profile", "remove-profile", "create-or-skip-new-profile"),
    ),
)


def navigation_items_for(user_profile: Optional[UserProfile]) -> list[NavigationItem]:
    """The sections this profile may see, in navigation order."""
    return [item for item in NAVIGATION_ITEMS if item.is_allowed(user_profile)]
