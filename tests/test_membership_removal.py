from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase

from webcaf.webcaf.models import Organisation, UserProfile, UserProfileRole, UserRole
from webcaf.webcaf.utils.role_assignments import grant_role, remove_membership, revoke_role


class MembershipRemovalTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.granter = User.objects.create_superuser(username="membership-granter", password=None)
        cls.remover = User.objects.create_user(username="membership-lead")
        cls.member = User.objects.create_user(username="membership-target")
        cls.organisation = Organisation.objects.create(
            name="Removal council", organisation_type="council", gss_code="E06000001"
        )
        cls.other_organisation = Organisation.objects.create(
            name="Other removal organisation", organisation_type="mhclg"
        )
        cls.acting_profile = UserProfile.objects.create(
            user=cls.remover, organisation=cls.organisation, role="organisation_lead"
        )
        cls.profile = UserProfile.objects.create(
            user=cls.member, organisation=cls.organisation, role="organisation_user"
        )

    def grant(self, code, profile=None):
        return grant_role((profile or self.profile).pk, UserRole.objects.get(code=code).pk, self.granter)

    def remove(self):
        remove_membership(
            self.profile.pk,
            self.remover,
            acting_profile_id=self.acting_profile.pk,
            organisation_id=self.organisation.pk,
        )

    def test_lead_removes_all_roles_with_attribution_without_admin_permissions(self):
        assignments = [self.grant(code) for code in ["caf_lead", "collaborator", "systems_mapper"]]
        other_profile = UserProfile.objects.create(user=self.member, organisation=self.other_organisation)
        other_assignment = self.grant("mhclg_super_user", profile=other_profile)
        profile_id = self.profile.pk
        self.assertFalse(self.remover.has_perm("webcaf.delete_userprofilerole"))
        with self.assertRaises(PermissionDenied):
            revoke_role(assignments[0].pk, self.remover)

        self.remove()

        self.assertFalse(UserProfile.objects.filter(pk=profile_id).exists())
        self.assertFalse(UserProfileRole.objects.filter(user_profile_id=profile_id).exists())
        self.assertTrue(User.objects.filter(pk=self.member.pk).exists())
        self.assertTrue(UserProfile.objects.filter(pk=self.acting_profile.pk).exists())
        self.assertTrue(UserProfile.objects.filter(pk=other_profile.pk).exists())
        self.assertTrue(UserProfileRole.objects.filter(pk=other_assignment.pk).exists())
        self.assertEqual(other_assignment.history.count(), 1)
        for assignment in assignments:
            history = list(UserProfileRole.history.filter(id=assignment.pk).order_by("history_id"))
            self.assertEqual([record.history_type for record in history], ["+", "-"])
            self.assertEqual(history[0].history_user_id, self.granter.pk)
            self.assertEqual(history[1].history_user_id, self.remover.pk)
            self.assertEqual(history[1].granted_by_id, self.granter.pk)
            self.assertEqual(history[1].granted_at, assignment.granted_at)
        self.assertEqual(UserProfile.history.filter(id=profile_id).latest().history_user_id, self.remover.pk)
        self.assertFalse(self.remover.has_perm("webcaf.delete_userprofilerole"))

    def test_unassigned_membership_can_still_be_removed(self):
        self.remove()

        self.assertFalse(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.member.pk).exists())

    def test_cyber_advisor_retains_existing_removal_authority(self):
        self.acting_profile.role = "cyber_advisor"
        self.acting_profile.save(update_fields=["role"])
        assignment = self.grant("caf_lead")

        self.remove()

        self.assertFalse(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.latest().history_user_id, self.remover.pk)

    def test_removing_own_membership_preserves_existing_permission_behaviour(self):
        assignment = self.grant("caf_lead", profile=self.acting_profile)
        acting_profile_id = self.acting_profile.pk

        remove_membership(
            acting_profile_id,
            self.remover,
            acting_profile_id=acting_profile_id,
            organisation_id=self.organisation.pk,
        )

        self.assertFalse(UserProfile.objects.filter(pk=acting_profile_id).exists())
        self.assertTrue(User.objects.filter(pk=self.remover.pk).exists())
        self.assertTrue(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.latest().history_user_id, self.remover.pk)

    def test_other_roles_cannot_remove_memberships(self):
        assignment = self.grant("caf_lead")
        acting = UserProfile.objects.get(pk=self.acting_profile.pk)
        acting.role = "organisation_user"
        acting.save(update_fields=["role"])

        with self.assertRaises(PermissionDenied):
            self.remove()

        self.assertTrue(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.count(), 1)

    def test_acting_membership_must_belong_to_the_requesting_user(self):
        assignment = self.grant("caf_lead")

        with self.assertRaises(PermissionDenied):
            remove_membership(
                self.profile.pk,
                self.granter,
                acting_profile_id=self.acting_profile.pk,
                organisation_id=self.organisation.pk,
            )

        self.assertTrue(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.count(), 1)

    def test_inactive_account_is_rechecked_in_the_database(self):
        assignment = self.grant("caf_lead")
        User.objects.filter(pk=self.remover.pk).update(is_active=False)
        self.assertTrue(self.remover.is_active)

        with self.assertRaises(PermissionDenied):
            self.remove()

        self.assertTrue(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.count(), 1)

    def test_moved_acting_membership_cannot_change_the_request_scope(self):
        assignment = self.grant("caf_lead")
        acting = UserProfile.objects.get(pk=self.acting_profile.pk)
        acting.organisation = self.other_organisation
        acting.save(update_fields=["organisation"])

        with self.assertRaises(PermissionDenied):
            self.remove()

        self.assertTrue(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.count(), 1)

    def test_deleted_acting_membership_cannot_authorise_removal(self):
        assignment = self.grant("caf_lead")
        UserProfile.objects.get(pk=self.acting_profile.pk).delete()

        with self.assertRaises(PermissionDenied):
            self.remove()

        self.assertTrue(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.count(), 1)

    def test_cross_organisation_target_cannot_be_removed(self):
        other_profile = UserProfile.objects.create(user=self.member, organisation=self.other_organisation)
        assignment = self.grant("mhclg_super_user", profile=other_profile)

        with self.assertRaises(PermissionDenied):
            remove_membership(
                other_profile.pk,
                self.remover,
                acting_profile_id=self.acting_profile.pk,
                organisation_id=self.organisation.pk,
            )

        self.assertTrue(UserProfile.objects.filter(pk=other_profile.pk).exists())
        self.assertTrue(UserProfile.objects.filter(pk=self.profile.pk).exists())
        self.assertEqual(assignment.history.count(), 1)

    def test_missing_target_is_a_controlled_validation_error(self):
        with self.assertRaisesMessage(ValidationError, "The profile changed."):
            remove_membership(
                999999,
                self.remover,
                acting_profile_id=self.acting_profile.pk,
                organisation_id=self.organisation.pk,
            )

    def test_failed_profile_deletion_rolls_back_all_revocations_and_history(self):
        assignments = [self.grant(code) for code in ["caf_lead", "collaborator", "systems_mapper"]]
        assignments_before = list(UserProfileRole.objects.order_by("pk").values())
        history_before = list(UserProfileRole.history.order_by("history_id").values())
        profiles_before = list(UserProfile.objects.order_by("pk").values())

        with patch.object(UserProfile, "delete", side_effect=ValidationError("Simulated removal failure.")):
            with self.assertRaises(ValidationError):
                self.remove()

        self.assertEqual(list(UserProfileRole.objects.order_by("pk").values()), assignments_before)
        self.assertEqual(list(UserProfileRole.history.order_by("history_id").values()), history_before)
        self.assertEqual(list(UserProfile.objects.order_by("pk").values()), profiles_before)
        for assignment in assignments:
            self.assertEqual(assignment.history.count(), 1)


class ConcurrentMembershipRemovalTest(TransactionTestCase):
    def run_grant_and_remove(self, grant_first):
        granter = User.objects.create_superuser(username="concurrent-membership-granter", password=None)
        remover = User.objects.create_user(username="concurrent-membership-lead")
        member = User.objects.create_user(username="concurrent-membership-target")
        organisation = Organisation.objects.create(name="Concurrent membership removal", organisation_type="mhclg")
        acting_profile = UserProfile.objects.create(user=remover, organisation=organisation, role="organisation_lead")
        profile = UserProfile.objects.create(user=member, organisation=organisation, role="organisation_user")
        profile_id = profile.pk
        role, _ = UserRole.objects.get_or_create(
            code="mhclg_super_user", defaults={"role_name": "MHCLG Super User", "group": "mhclg"}
        )
        first_locked = Event()
        second_attempting_lock = Event()

        def hold_first_lock(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if '"webcaf_organisation"' in sql and "FOR UPDATE" in sql:
                first_locked.set()
                self.assertTrue(second_attempting_lock.wait(timeout=10), "Second operation did not attempt the lock")
            return result

        def signal_second_lock(execute, sql, params, many, context):
            if '"webcaf_organisation"' in sql and "FOR UPDATE" in sql:
                second_attempting_lock.set()
            return execute(sql, params, many, context)

        def attempt(first):
            close_old_connections()
            try:
                actor = User.objects.get(pk=granter.pk if first == grant_first else remover.pk)
                if not first:
                    self.assertTrue(first_locked.wait(timeout=10), "First operation did not acquire the lock")
                with connection.execute_wrapper(hold_first_lock if first else signal_second_lock):
                    try:
                        if first == grant_first:
                            grant_role(profile_id, role.pk, actor)
                            return "granted"
                        remove_membership(
                            profile_id,
                            actor,
                            acting_profile_id=acting_profile.pk,
                            organisation_id=organisation.pk,
                        )
                        return "removed"
                    except ValidationError:
                        return "refused"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(attempt, True)
            second = executor.submit(attempt, False)
            self.assertEqual(first.result(timeout=20), "granted" if grant_first else "removed")
            self.assertEqual(second.result(timeout=20), "removed" if grant_first else "refused")

        self.assertFalse(UserProfile.objects.filter(pk=profile_id).exists())
        self.assertFalse(UserProfileRole.objects.filter(user_profile_id=profile_id).exists())
        self.assertTrue(UserProfile.objects.filter(pk=acting_profile.pk).exists())
        history = list(UserProfileRole.history.filter(user_profile_id=profile_id).order_by("history_id"))
        self.assertEqual([record.history_type for record in history], ["+", "-"] if grant_first else [])
        if grant_first:
            self.assertEqual(history[0].history_user_id, granter.pk)
            self.assertEqual(history[1].history_user_id, remover.pk)

    def test_grant_committed_first_is_revoked_by_the_membership_removal(self):
        self.run_grant_and_remove(grant_first=True)

    def test_membership_removal_committed_first_refuses_the_concurrent_grant(self):
        self.run_grant_and_remove(grant_first=False)
