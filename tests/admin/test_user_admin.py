from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase
from django.urls import reverse

from webcaf.webcaf.models import Organisation, UserProfile


class UserAdminTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.operator = User.objects.create_superuser(username="user-admin-operator", password=None)
        cls.existing = User.objects.create_user(username="alice@example.gov.uk", email="alice@example.gov.uk")
        cls.member = User.objects.create_user(username="temporary-user", email="temporary@example.gov.uk")
        organisation = Organisation.objects.create(name="User admin council")
        UserProfile.objects.create(user=cls.existing, organisation=organisation, role="organisation_lead")
        UserProfile.objects.create(user=cls.member, organisation=organisation, role="organisation_user")
        cls.group = Group.objects.create(name="User admin test group")
        cls.member.groups.add(cls.group)

    def setUp(self):
        self.client.force_login(self.operator)

    def post_change(self, user, **changes):
        data = {
            "username": user.username,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "is_active": user.is_active,
            "is_staff": user.is_staff,
            "is_superuser": user.is_superuser,
            "date_joined_0": "2026-12-02",
            "date_joined_1": "12:00:00",
            "groups": list(user.groups.values_list("pk", flat=True)),
            "user_permissions": list(user.user_permissions.values_list("pk", flat=True)),
            "_save": "Save",
            **changes,
        }
        return self.client.post(reverse("admin:auth_user_change", args=[user.pk]), data)

    def assert_field_error(self, response, field, message):
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["adminform"].form, field, message)

    def test_create_then_edit_cannot_introduce_case_only_duplicates(self):
        response = self.client.post(
            reverse("admin:auth_user_add"),
            {
                "username": "another-temporary-user",
                "usable_password": "false",  # pragma: allowlist secret
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        created = User.objects.get(username="another-temporary-user")
        users_before = list(User.objects.order_by("pk").values())
        profiles_before = list(UserProfile.objects.order_by("pk").values())
        groups_before = list(User.groups.through.objects.order_by("pk").values())
        logs_before = LogEntry.objects.count()

        response = self.post_change(created, username="ALICE@example.gov.uk", email="ALICE@example.gov.uk")

        self.assert_field_error(response, "username", "A user with that username already exists.")
        self.assert_field_error(response, "email", "A user with this email address and staff status already exists.")
        self.assertEqual(list(User.objects.order_by("pk").values()), users_before)
        self.assertEqual(list(UserProfile.objects.order_by("pk").values()), profiles_before)
        self.assertEqual(list(User.groups.through.objects.order_by("pk").values()), groups_before)
        self.assertEqual(LogEntry.objects.count(), logs_before)

    def test_change_rejects_duplicate_usernames_across_staff_statuses_and_inactive_accounts(self):
        for is_staff in (False, True):
            for is_active in (False, True):
                with self.subTest(is_staff=is_staff, is_active=is_active):
                    self.existing.is_staff = is_staff
                    self.existing.is_active = is_active
                    self.existing.save()

                    response = self.post_change(self.member, username="ALICE@example.gov.uk")

                    self.assert_field_error(response, "username", "A user with that username already exists.")
                    self.member.refresh_from_db()
                    self.assertEqual(self.member.username, "temporary-user")

    def test_change_rejects_identical_and_case_variant_emails_in_same_staff_category(self):
        for is_staff in (False, True):
            for is_active in (False, True):
                for email in ("alice@example.gov.uk", "ALICE@EXAMPLE.GOV.UK"):
                    with self.subTest(is_staff=is_staff, is_active=is_active, email=email):
                        self.existing.is_staff = is_staff
                        self.existing.is_active = is_active
                        self.existing.save()
                        response = self.post_change(self.member, email=email, is_staff=is_staff)

                        self.assert_field_error(
                            response, "email", "A user with this email address and staff status already exists."
                        )
                        self.member.refresh_from_db()
                        self.assertEqual(self.member.email, "temporary@example.gov.uk")
                        self.assertFalse(self.member.is_staff)

    def test_change_allows_staff_and_non_staff_to_share_email_with_different_usernames(self):
        for existing_is_staff in (False, True):
            with self.subTest(existing_is_staff=existing_is_staff):
                self.existing.is_staff = existing_is_staff
                self.existing.save()

                response = self.post_change(self.member, email="ALICE@example.gov.uk", is_staff=not existing_is_staff)

                self.assertEqual(response.status_code, 302)
                self.member.refresh_from_db()
                self.assertEqual(self.member.email, "ALICE@example.gov.uk")
                self.assertEqual(self.member.is_staff, not existing_is_staff)

    def test_changing_only_staff_status_cannot_introduce_email_collision(self):
        for existing_is_staff in (False, True):
            with self.subTest(existing_is_staff=existing_is_staff):
                self.existing.is_staff = existing_is_staff
                self.existing.save()
                self.member.email = "ALICE@example.gov.uk"
                self.member.is_staff = not existing_is_staff
                self.member.save()

                response = self.post_change(self.member, is_staff=existing_is_staff)

                self.assert_field_error(
                    response, "email", "A user with this email address and staff status already exists."
                )
                self.member.refresh_from_db()
                self.assertEqual(self.member.is_staff, not existing_is_staff)

    def test_change_validates_email_against_new_staff_status_not_previous_status(self):
        response = self.post_change(self.member, email="alice@example.gov.uk", is_staff=True)
        self.assertEqual(response.status_code, 302)
        self.member.refresh_from_db()

        response = self.post_change(self.member, email="unique@example.gov.uk", is_staff=False)

        self.assertEqual(response.status_code, 302)
        self.member.refresh_from_db()
        self.assertEqual(self.member.email, "unique@example.gov.uk")
        self.assertFalse(self.member.is_staff)

    def test_change_allows_multiple_blank_emails(self):
        self.existing.email = ""
        self.existing.save()

        response = self.post_change(self.member, email="")

        self.assertEqual(response.status_code, 302)
        self.member.refresh_from_db()
        self.assertEqual(self.member.email, "")

    def test_change_excludes_own_username_and_email_and_preserves_case(self):
        for username, email in (
            ("alice@example.gov.uk", "alice@example.gov.uk"),
            ("ALICE@example.gov.uk", "ALICE@example.gov.uk"),
        ):
            with self.subTest(username=username):
                response = self.post_change(self.existing, username=username, email=email, first_name="Alice")

                self.assertEqual(response.status_code, 302)
                self.existing.refresh_from_db()
                self.assertEqual(self.existing.username, username)
                self.assertEqual(self.existing.email, email)
                self.assertEqual(self.existing.first_name, "Alice")

    def test_normal_edit_preserves_password_groups_permissions_and_memberships(self):
        permission = Permission.objects.get(codename="view_user", content_type__app_label="auth")
        self.member.user_permissions.add(permission)
        password_before = self.member.password
        profiles_before = list(UserProfile.objects.order_by("pk").values())

        response = self.post_change(self.member, first_name="Updated")

        self.assertEqual(response.status_code, 302)
        self.member.refresh_from_db()
        self.assertEqual(self.member.first_name, "Updated")
        self.assertEqual(self.member.password, password_before)
        self.assertEqual(list(self.member.groups.all()), [self.group])
        self.assertEqual(list(self.member.user_permissions.all()), [permission])
        self.assertEqual(list(UserProfile.objects.order_by("pk").values()), profiles_before)

    def test_add_retains_case_insensitive_username_validation(self):
        response = self.client.post(
            reverse("admin:auth_user_add"),
            {
                "username": "ALICE@example.gov.uk",
                "usable_password": "false",  # pragma: allowlist secret
                "_save": "Save",
            },
        )

        self.assert_field_error(response, "username", "A user with that username already exists.")
        self.assertEqual(User.objects.filter(username__iexact=self.existing.username).count(), 1)

    def test_staff_without_permissions_cannot_add_or_change_users(self):
        staff = User.objects.create_user(username="unprivileged-user-admin", is_staff=True)
        self.client.force_login(staff)

        response = self.post_change(self.member, first_name="Unauthorised")
        self.assertEqual(response.status_code, 403)
        self.member.refresh_from_db()
        self.assertEqual(self.member.first_name, "")

        response = self.client.post(
            reverse("admin:auth_user_add"),
            {
                "username": "unauthorised-new-user",
                "usable_password": "false",  # pragma: allowlist secret
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.filter(username="unauthorised-new-user").exists())
