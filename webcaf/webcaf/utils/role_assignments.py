"""Validated LG assignment writes, separate from legacy application permissions."""

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from webcaf.webcaf.models import Organisation, UserProfile, UserProfileRole, UserRole
from webcaf.webcaf.utils.permission import PermissionUtil
from webcaf.webcaf.utils.role_combinations import validate_role_combination

ROLE_GROUP_BY_ORGANISATION_TYPE: dict[str, str] = {
    "council": UserRole.Group.COUNCIL,
    "mhclg": UserRole.Group.MHCLG,
    "independent-assurer": UserRole.Group.ASSURER,
}


def validate_role_eligibility(organisation_type: str | None, role_group: str) -> None:
    expected_group = ROLE_GROUP_BY_ORGANISATION_TYPE.get(organisation_type or "")
    if expected_group is None or expected_group != role_group:
        raise ValidationError("This role is not eligible for the profile's organisation type.", code="ineligible_role")


def validate_organisation_role_groups(organisation_id: int, organisation_type: str | None) -> None:
    assignments = UserProfileRole.objects.filter(organisation_id=organisation_id)
    expected_group = ROLE_GROUP_BY_ORGANISATION_TYPE.get(organisation_type or "")
    if expected_group is not None:
        assignments = assignments.exclude(user_role__group=expected_group)
    if assignments.exists():
        raise ValidationError("Remove incompatible role assignments before changing the organisation type.")


def _require_permission(actor: User, permission: str) -> None:
    if not actor or not actor.pk or not actor.is_active or not actor.has_perm(permission):
        raise PermissionDenied("You do not have permission to manage these role assignments.")


def lock_profile(profile_id: int, *, target_organisation_id: int | None = None) -> UserProfile:
    """Lock a membership in the common organisation/profile order within a transaction."""
    try:
        organisation_id = UserProfile.objects.values_list("organisation_id", flat=True).get(pk=profile_id)
        # Lock both ends of a membership move in a stable order before the
        # profile, so opposite moves cannot deadlock on organisation FK checks.
        organisation_ids = {organisation_id}
        if target_organisation_id is not None:
            organisation_ids.add(target_organisation_id)
        organisations = {
            organisation.pk: organisation
            for organisation in Organisation.objects.select_for_update().filter(pk__in=organisation_ids).order_by("pk")
        }
        if organisation_id not in organisations:
            raise Organisation.DoesNotExist
        profile = UserProfile.objects.select_for_update().get(pk=profile_id, organisation_id=organisation_id)
    except (UserProfile.DoesNotExist, Organisation.DoesNotExist) as exc:
        raise ValidationError("The profile changed. Reload it before granting or removing roles.") from exc
    profile.organisation = organisations[organisation_id]
    return profile


@transaction.atomic
def validate_grant(user_profile_id: int, user_role_id: int, actor: User) -> tuple[UserProfile, UserRole]:
    """Validate under locks; grant_role keeps these locks through persistence."""
    _require_permission(actor, "webcaf.add_userprofilerole")
    profile = lock_profile(user_profile_id)
    try:
        role = UserRole.objects.get(pk=user_role_id)
    except UserRole.DoesNotExist as exc:
        raise ValidationError("The role no longer exists. Reload the catalogue before granting it.") from exc
    assignments = list(profile.role_assignments.select_related("user_role"))
    if any(assignment.user_role_id == role.pk for assignment in assignments):
        raise ValidationError("This role is already assigned to the profile.", code="duplicate_role")
    # Check the resulting set, including any assignments created outside this API.
    for assigned_role in [*(assignment.user_role for assignment in assignments), role]:
        validate_role_eligibility(profile.organisation.organisation_type, assigned_role.group)
    validate_role_combination([*(assignment.user_role.code for assignment in assignments), role.code])
    return profile, role


@transaction.atomic
def grant_role(user_profile_id: int, user_role_id: int, actor: User) -> UserProfileRole:
    profile, role = validate_grant(user_profile_id, user_role_id, actor)
    assignment = UserProfileRole(
        user_profile=profile, user_role=role, organisation=profile.organisation, granted_by=actor
    )
    assignment._history_user = actor
    assignment.save()
    return assignment


@transaction.atomic
def revoke_role(assignment_id: int, actor: User) -> None:
    _require_permission(actor, "webcaf.delete_userprofilerole")
    try:
        profile_id = UserProfileRole.objects.values_list("user_profile_id", flat=True).get(pk=assignment_id)
        profile = lock_profile(profile_id)
        assignment = UserProfileRole.objects.get(pk=assignment_id, user_profile=profile)
    except UserProfileRole.DoesNotExist as exc:
        raise ValidationError("This role assignment no longer exists.", code="assignment_not_found") from exc
    assignment._history_user = actor
    assignment.delete()


@transaction.atomic
def remove_membership(user_profile_id: int, actor: User, *, acting_profile_id: int, organisation_id: int) -> None:
    """Remove a membership under existing organisation-scoped user-management authority.

    This authority includes revoking the target's assignments only as part of
    deleting that membership; standalone grant/revoke permissions are unchanged.
    """
    if not actor or not actor.pk or not actor.is_active:
        raise PermissionDenied("You are not allowed to remove this user profile.")
    try:
        Organisation.objects.select_for_update().get(pk=organisation_id)
    except Organisation.DoesNotExist as exc:
        raise PermissionDenied("You no longer have access to this organisation.") from exc

    # Recheck both the acting membership and target after locking. Lock profiles
    # by PK so two user-removal requests in one organisation use the same order.
    profiles = {
        profile.pk: profile
        for profile in UserProfile.objects.select_for_update()
        .filter(organisation_id=organisation_id, pk__in={acting_profile_id, user_profile_id})
        .order_by("pk")
    }
    acting_profile = profiles.get(acting_profile_id)
    if (
        acting_profile is None
        or acting_profile.user_id != actor.pk
        or not User.objects.filter(pk=actor.pk, is_active=True).exists()
        or not PermissionUtil.current_user_can_delete_user(acting_profile)
    ):
        raise PermissionDenied("You are not allowed to remove users from this organisation.")

    profile = profiles.get(user_profile_id)
    if profile is None:
        if UserProfile.objects.filter(pk=user_profile_id).exists():
            raise PermissionDenied("You are not allowed to delete this user profile in a different organisation.")
        raise ValidationError("The profile changed. Reload it before granting or removing roles.")

    # Use fresh database rows, not a potentially prefetched assignment cache.
    for assignment in UserProfileRole.objects.filter(user_profile_id=profile.pk).order_by("pk"):
        assignment._history_user = actor
        assignment.delete()
    profile._history_user = actor
    profile.delete()
