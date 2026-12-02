from collections.abc import Callable
from dataclasses import dataclass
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
    # the current one on its inner pages. A trailing colon matches a namespace.
    also_current_on: tuple[str, ...] = ()

    def is_current(self, view_name: Optional[str]) -> bool:
        if not view_name:
            return False
        if view_name == self.url_name:
            return True
        return any(
            view_name.startswith(name) if name.endswith(":") else view_name == name for name in self.also_current_on
        )


def _everyone_signed_in(user_profile: Optional[UserProfile]) -> bool:
    return True


def _allowed_by(permission_check: Callable[..., object]) -> Callable[[Optional[UserProfile]], bool]:
    """Use one of the existing PermissionUtil checks; a person with no profile is refused."""

    def is_allowed(user_profile: Optional[UserProfile]) -> bool:
        return user_profile is not None and bool(permission_check(user_profile))

    return is_allowed


# The sections of the service, in navigation order. Until the new screens are
# built, each opens the existing page that does the same job.
NAVIGATION_ITEMS: tuple[NavigationItem, ...] = (
    NavigationItem("Dashboard", "my-account", _everyone_signed_in),
    NavigationItem(
        "Services and systems",
        "view-systems",
        _allowed_by(PermissionUtil.current_user_can_view_systems),
        also_current_on=("create-new-system", "edit-system", "create-or-skip-new-system"),
    ),
    NavigationItem(
        "Assessments",
        "view-draft-assessments",
        _allowed_by(PermissionUtil.current_user_can_view_assessments),
        also_current_on=("view-submitted-assessments",),
    ),
    NavigationItem(
        "Improvement plan",
        "tip:list",
        _allowed_by(PermissionUtil.current_user_can_view_tips),
        also_current_on=("tip:",),
    ),
    NavigationItem(
        "People",
        "view-profiles",
        _allowed_by(PermissionUtil.current_user_can_view_users),
        also_current_on=("create-new-profile", "edit-profile", "remove-profile", "create-or-skip-new-profile"),
    ),
)


def navigation_items_for(user_profile: Optional[UserProfile]) -> list[NavigationItem]:
    """The sections this profile may see, in navigation order."""
    return [item for item in NAVIGATION_ITEMS if item.is_allowed(user_profile)]
