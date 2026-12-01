from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.forms.user_profile import UserProfileForm
from webcaf.webcaf.models import UserProfile, UserProfileRole, UserRole
from webcaf.webcaf.utils.role_assignments import grant_role
from webcaf.webcaf.views.user_profiles import UserProfileView


@pytest.mark.django_db
class TestUserProfileView(BaseViewTest):
    def setUp(self):
        """Set up test client and session"""
        self.client = Client()
        # Use organisation lead as they have permission to manage users
        self.org_lead_user = self.org_map[self.organisation_name]["users"]["organisation_lead"]
        self.org_lead_profile = UserProfile.objects.get(user=self.org_lead_user, organisation=self.test_organisation)

        # Create a user profile to edit
        self.target_user = User.objects.create_user(username="testuser@example.com", email="testuser@example.com")
        self.target_profile = UserProfile.objects.create(
            user=self.target_user, organisation=self.test_organisation, role="organisation_user"
        )

        self.client.force_login(self.org_lead_user)
        session = self.client.session
        session["current_profile_id"] = self.org_lead_profile.id
        session.save()

    def test_duplicate_membership_is_a_form_error_not_a_server_error(self):
        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": self.target_user.email.upper(),
                "role": "organisation_lead",
                "first_name": "Changed",
                "last_name": "Name",
                "action": "confirm",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, UserProfileForm.duplicate_membership_message)
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.role, "organisation_user")

    def test_missing_and_cross_organisation_edit_targets_cannot_create_memberships(self):
        other_profile = UserProfile.objects.get(
            organisation=self.org_map["Medium organisation"]["organisation"], role="organisation_user"
        )
        users_before = list(User.objects.order_by("pk").values())
        profiles_before = list(UserProfile.objects.order_by("pk").values())
        history_count = UserProfile.history.count()

        for profile_id in [999999, other_profile.pk]:
            for method in ["get", "post"]:
                with self.subTest(profile_id=profile_id, method=method):
                    url = reverse("edit-profile", kwargs={"user_profile_id": profile_id})
                    if method == "get":
                        response = self.client.get(url)
                    else:
                        response = self.client.post(
                            url,
                            {
                                "email": "must-not-be-created@example.gov.uk",
                                "first_name": "Unexpected",
                                "last_name": "Member",
                                "role": "organisation_user",
                                "action": "confirm",
                            },
                        )

                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(list(User.objects.order_by("pk").values()), users_before)
                    self.assertEqual(list(UserProfile.objects.order_by("pk").values()), profiles_before)
                    self.assertEqual(UserProfile.history.count(), history_count)

    def test_edit_rechecks_organisation_access_after_an_admin_moves_the_profile(self):
        destination = self.org_map["Medium organisation"]["organisation"]
        get_form_kwargs = UserProfileView.get_form_kwargs
        users_before = list(User.objects.order_by("pk").values())
        move_history_counts = []

        def move_after_lookup(view):
            kwargs = get_form_kwargs(view)
            moved = UserProfile.objects.get(pk=self.target_profile.pk)
            moved.organisation = destination
            moved.save(update_fields=["organisation"])
            move_history_counts.append(UserProfile.history.count())
            return kwargs

        with patch.object(UserProfileView, "get_form_kwargs", new=move_after_lookup):
            response = self.client.post(
                reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.pk}),
                {
                    "email": "must-not-be-created-after-move@example.gov.uk",
                    "first_name": "Unexpected",
                    "last_name": "Change",
                    "role": "organisation_lead",
                    "action": "confirm",
                },
            )

        self.assertEqual(response.status_code, 403)
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.organisation_id, destination.pk)
        self.assertEqual(self.target_profile.user_id, self.target_user.pk)
        self.assertEqual(self.target_profile.role, "organisation_user")
        self.assertEqual(list(User.objects.order_by("pk").values()), users_before)
        self.assertEqual(UserProfile.history.count(), move_history_counts[0])

    def test_legacy_user_management_cannot_transfer_lg_assignments_by_email(self):
        self.test_organisation.organisation_type = "mhclg"
        self.test_organisation.save(update_fields=["organisation_type"])
        operator = User.objects.create_superuser(username="view-role-operator", password=None)
        assignment = grant_role(self.target_profile.pk, UserRole.objects.get(code="mhclg_super_user").pk, operator)
        replacement = User.objects.create_user(username="replacement", email="replacement@example.gov.uk")
        self.assertFalse(self.org_lead_user.has_perm("webcaf.add_userprofilerole"))

        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.pk}),
            data={
                "email": replacement.email,
                "role": "organisation_user",
                "first_name": "Changed",
                "last_name": "Name",
                "action": "confirm",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Remove role assignments before changing")
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.user_id, self.target_user.pk)
        self.assertEqual(assignment.history.count(), 1)

    def test_create_user_with_mixed_case_email_is_lowercased(self):
        """
        When creating a user with a mixed-case email address via CreateUserProfileView,
        the email should be saved in lowercase and the username should match the email.
        """
        mixed_email = "NewUser@BigOrganisation.gov.uk"
        expected_email = mixed_email.lower()

        # First GET to initialise any view state
        self.client.get(reverse("create-new-profile"))

        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": mixed_email,
                "role": "organisation_user",
                "first_name": "New",
                "last_name": "Person",
                "action": "confirm",
            },
        )

        # Should redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

        # User should be created with lowercased email and username
        user = User.objects.get(email=expected_email)
        self.assertEqual(user.username, expected_email)

        # A UserProfile should be created for the same organisation
        profile = UserProfile.objects.get(user=user, organisation=self.test_organisation)
        self.assertEqual(profile.role, "organisation_user")

    def test_confirmation_displays_and_submits_the_original_email_casing(self):
        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": "New.Person@BigOrganisation.gov.uk",
                "role": "organisation_user",
                "first_name": "New",
                "last_name": "Person",
            },
        )

        self.assertTemplateUsed(response, "users/user-confirm.html")
        self.assertContains(response, 'name="email" value="New.Person@BigOrganisation.gov.uk"')
        self.assertContains(response, "New.Person@BigOrganisation.gov.uk", count=2)
        self.assertFalse(User.objects.filter(email__iexact="new.person@bigorganisation.gov.uk").exists())

    def test_invalid_email_is_rejected_on_initial_and_confirmation_posts(self):
        for email in ("not-an-email", "new-email@@bigorganisation.gov.uk"):
            for action in (None, "confirm"):
                with self.subTest(email=email, action=action):
                    data = {
                        "email": email,
                        "role": "organisation_user",
                        "first_name": "New",
                        "last_name": "Person",
                    }
                    if action:
                        data["action"] = action
                    user_count = User.objects.count()
                    profile_count = UserProfile.objects.count()

                    response = self.client.post(reverse("create-new-profile"), data=data)

                    self.assertContains(response, "You must add a valid email address")
                    self.assertTemplateUsed(response, "users/user.html")
                    self.assertNotIn("action", response.context["form"].errors)
                    self.assertIn("email", response.context["form"].errors)
                    self.assertEqual(User.objects.count(), user_count)
                    self.assertEqual(UserProfile.objects.count(), profile_count)

    def test_invalid_email_edit_does_not_change_user_or_profile(self):
        users_before = list(User.objects.order_by("pk").values())
        profiles_before = list(UserProfile.objects.order_by("pk").values())

        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.pk}),
            data={
                "email": "not-an-email",
                "role": "organisation_lead",
                "first_name": "Changed",
                "last_name": "Name",
                "action": "confirm",
            },
        )

        self.assertContains(response, "You must add a valid email address")
        self.assertEqual(list(User.objects.order_by("pk").values()), users_before)
        self.assertEqual(list(UserProfile.objects.order_by("pk").values()), profiles_before)

    def test_ambiguous_email_shows_support_error_without_changes(self):
        User.objects.create_user(username="duplicate-one", email="Duplicate@bigorganisation.gov.uk")
        User.objects.create_user(username="duplicate-two", email="duplicate@bigorganisation.gov.uk")
        users_before = list(User.objects.order_by("pk").values())
        profiles_before = list(UserProfile.objects.order_by("pk").values())

        for action in (None, "confirm"):
            with self.subTest(action=action):
                data = {
                    "email": "DUPLICATE@bigorganisation.gov.uk",
                    "role": "organisation_user",
                    "first_name": "New",
                    "last_name": "Person",
                }
                if action:
                    data["action"] = action
                response = self.client.post(reverse("create-new-profile"), data=data)

                self.assertContains(response, UserProfileForm.ambiguous_email_message)
                self.assertNotContains(response, "You must add a valid email address")
                self.assertTemplateUsed(response, "users/user.html")
                self.assertEqual(list(User.objects.order_by("pk").values()), users_before)
                self.assertEqual(list(UserProfile.objects.order_by("pk").values()), profiles_before)

    def test_save_time_conflict_is_displayed_as_a_form_error(self):
        with patch.object(
            UserProfileForm,
            "save",
            side_effect=ValidationError({"email": UserProfileForm.username_conflict_message}),
        ):
            response = self.client.post(
                reverse("create-new-profile"),
                data={
                    "email": "new@bigorganisation.gov.uk",
                    "role": "organisation_user",
                    "first_name": "New",
                    "last_name": "Person",
                    "action": "confirm",
                },
            )

        self.assertContains(response, UserProfileForm.username_conflict_message)
        self.assertTemplateUsed(response, "users/user.html")
        self.assertFalse(User.objects.filter(email="new@bigorganisation.gov.uk").exists())

    def test_form_valid_saves_profile_changes(self):
        """Test that form_valid saves the user profile with valid data
        Converting organisation user to organisation lead
        """
        # Get the edit profile page first
        self.client.get(reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}))

        # Post valid data with action=confirm
        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}),
            data={
                "email": self.target_user.email,
                "role": "organisation_lead",
                "first_name": "Test",
                "last_name": "User",
                "action": "confirm",
            },
        )

        # Refresh from database
        self.target_profile.refresh_from_db()

        # Assert the role was updated
        self.assertEqual(self.target_profile.role, "organisation_lead")
        self.assertEqual(self.target_profile.user.first_name, "Test")
        self.assertEqual(self.target_profile.user.last_name, "User")
        # Assert redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

    def test_form_valid_saves_profile_changes_with_email(self):
        """Test that form_valid saves the user profile with valid data
        Converting organisation user to organisation lead
        """
        # Get the edit profile page first
        self.client.get(reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}))

        # Post valid data with action=confirm
        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}),
            data={
                "email": "new-email@bigorganisation.gov.uk",
                "role": "organisation_lead",
                "action": "confirm",
                "first_name": "Test",
                "last_name": "User",
            },
        )

        # Refresh from database
        self.target_profile.refresh_from_db()

        # Assert the role was updated
        self.assertEqual(self.target_profile.role, "organisation_lead")
        self.assertEqual(self.target_profile.user.email, "new-email@bigorganisation.gov.uk")
        self.assertEqual(self.target_profile.user.username, "new-email@bigorganisation.gov.uk")
        # Assert redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

    def test_form_valid_returns_to_form_with_change_action(self):
        """Test that form_valid returns to edit form when action is 'change'"""
        # Get the edit profile page first
        self.client.get(reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}))

        # Post with action=change
        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}),
            data={
                "email": self.target_user.email,
                "role": "organisation_lead",
                "action": "change",
                "first_name": "Test",
                "last_name": "User",
            },
        )

        # Should show confirmation template
        self.assertEqual(response.status_code, 200)
        self.assertIn("users/user.html", [t.name for t in response.templates])

    def test_form_valid_raises_permission_error_for_cyber_advisor_role(self):
        """
        Test that form_valid raises PermissionDenied when trying to set cyber_advisor role
        Not allowed to change role to cyber_advisor
        """
        # Get the edit profile page first
        self.client.get(reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}))

        # Assert PermissionDenied is raised when trying to set cyber_advisor role
        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}),
            data={
                "email": self.target_user.email,
                "role": "cyber_advisor",
                "action": "confirm",
                "first_name": "Test",
                "last_name": "User",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_form_valid_does_not_save_with_change_action(self):
        """Test that form_valid does not persist changes when action is 'change'"""
        original_role = self.target_profile.role

        # Get the edit profile page first
        self.client.get(reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}))

        # Post with action=change
        self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}),
            data={
                "email": self.target_user.email,
                "role": "organisation_lead",
                "action": "change",
                "first_name": "Test",
                "last_name": "User",
            },
        )

        # Refresh from database
        self.target_profile.refresh_from_db()

        # Assert the role was NOT updated
        self.assertEqual(self.target_profile.role, original_role)

    def test_create_profile(self):
        """Test creating a new user profile"""
        new_email = "newuser@bigorganisation.gov.uk"

        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": new_email,
                "role": "organisation_user",
                "action": "confirm",
                "first_name": "Test",
                "last_name": "User",
            },
        )

        # Assert user was created
        self.assertTrue(User.objects.filter(email=new_email).exists())
        created_user = User.objects.get(email=new_email)

        # Assert profile was created
        self.assertTrue(UserProfile.objects.filter(user=created_user, organisation=self.test_organisation).exists())

        created_profile = UserProfile.objects.get(user=created_user)
        self.assertEqual(created_profile.role, "organisation_user")

        # Assert redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

    def test_cyber_advisor_cannot_be_created_on_front_end(self):
        """
        This method ensures that a cyber_advisor role cannot be assigned on the front-end.
        """
        new_email = "cyberadvisor2@bigorganisation.gov.uk"

        # Get the create profile page
        self.client.get(reverse("create-new-profile"))

        # Assert PermissionDenied is raised when trying to create cyber_advisor
        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": new_email,
                "role": "cyber_advisor",
                "action": "confirm",
                "first_name": "Test",
                "last_name": "User",
            },
        )
        self.assertEqual(response.status_code, 403)
        # Assert user was not created with cyber_advisor role
        self.assertFalse(User.objects.filter(email=new_email).exists())

    def test_create_profile_with_new_email_creates_new_user(self):
        """
        When creating a profile with an email that doesn't match any existing user,
        a new user should be created and assigned to the profile.
        """
        new_email = "brandnew@bigorganisation.gov.uk"
        first_name = "Brand"
        last_name = "New"

        # Verify user doesn't exist
        self.assertFalse(User.objects.filter(email=new_email).exists())

        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": new_email,
                "role": "organisation_user",
                "action": "confirm",
                "first_name": first_name,
                "last_name": last_name,
            },
        )

        # Should redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

        # New user should be created
        self.assertTrue(User.objects.filter(email=new_email).exists())
        created_user = User.objects.get(email=new_email)
        self.assertEqual(created_user.first_name, first_name)
        self.assertEqual(created_user.last_name, last_name)
        self.assertEqual(created_user.username, new_email)

        # Profile should be created with the new user
        profile = UserProfile.objects.get(user=created_user, organisation=self.test_organisation)
        self.assertEqual(profile.role, "organisation_user")

    def test_create_profile_with_existing_email_associates_existing_user(self):
        """
        When creating a profile with an email that matches an existing user,
        that existing user should be associated with the profile without changing their name.
        """
        # Create an existing user without a profile in this organisation
        existing_email = "existing@bigorganisation.gov.uk"
        existing_user = User.objects.create_user(
            username=existing_email, email=existing_email, first_name="Old", last_name="Name"
        )

        new_first_name = "Updated"
        new_last_name = "Person"

        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": existing_email,
                "role": "organisation_user",
                "action": "confirm",
                "first_name": new_first_name,
                "last_name": new_last_name,
            },
        )

        # Should redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

        # Should not create a new user
        self.assertEqual(User.objects.filter(email=existing_email).count(), 1)

        # Adding a profile must not change the shared account's name.
        existing_user.refresh_from_db()
        self.assertEqual(existing_user.first_name, "Old")
        self.assertEqual(existing_user.last_name, "Name")

        # Profile should be created with the existing user
        profile = UserProfile.objects.get(user=existing_user, organisation=self.test_organisation)
        self.assertEqual(profile.role, "organisation_user")

    def test_add_existing_user_to_second_organisation_preserves_name_with_email_case_variant(self):
        existing_email = "Existing.Person@BigOrganisation.gov.uk"
        existing_user = User.objects.create(
            username="legacy-existing-user",
            email=existing_email,
            first_name="Original",
            last_name="Person",
        )
        original_organisation = self.org_map["Medium organisation"]["organisation"]
        original_profile = UserProfile.objects.create(
            user=existing_user, organisation=original_organisation, role="organisation_lead"
        )
        user_count = User.objects.count()

        response = self.client.post(
            reverse("create-new-profile"),
            data={
                "email": existing_email.lower(),
                "role": "organisation_user",
                "first_name": "Different",
                "last_name": "Name",
                "action": "confirm",
            },
        )

        self.assertRedirects(response, "/view-profiles/", fetch_redirect_response=False)
        self.assertEqual(User.objects.count(), user_count)
        existing_user.refresh_from_db()
        self.assertEqual(existing_user.first_name, "Original")
        self.assertEqual(existing_user.last_name, "Person")
        self.assertEqual(existing_user.email, existing_email)
        self.assertEqual(existing_user.username, "legacy-existing-user")
        original_profile.refresh_from_db()
        self.assertEqual(original_profile.user_id, existing_user.pk)
        self.assertEqual(original_profile.organisation_id, original_organisation.pk)
        self.assertEqual(original_profile.role, "organisation_lead")
        new_profile = UserProfile.objects.get(user=existing_user, organisation=self.test_organisation)
        self.assertEqual(new_profile.role, "organisation_user")
        self.assertEqual(existing_user.profiles.count(), 2)

    def test_update_profile_with_new_email_creates_new_user_and_orphans_old(self):
        """
        When updating a profile with an email that doesn't match any existing user,
        a new user should be created and assigned, and the old user should be orphaned.
        """
        # Keep reference to old user
        old_user = self.target_user
        old_user_id = old_user.id

        new_email = "completelynew@bigorganisation.gov.uk"
        new_first_name = "Completely"
        new_last_name = "New"

        # Verify new user doesn't exist
        self.assertFalse(User.objects.filter(email=new_email).exists())

        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}),
            data={
                "email": new_email,
                "role": "organisation_lead",
                "action": "confirm",
                "first_name": new_first_name,
                "last_name": new_last_name,
            },
        )

        # Should redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

        # New user should be created
        self.assertTrue(User.objects.filter(email=new_email).exists())
        new_user = User.objects.get(email=new_email)
        self.assertEqual(new_user.first_name, new_first_name)
        self.assertEqual(new_user.last_name, new_last_name)

        # Profile should now be associated with the new user
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.user.id, new_user.id)
        self.assertEqual(self.target_profile.role, "organisation_lead")

        # Old user should still exist but not be associated with any profile in this organisation
        old_user.refresh_from_db()
        self.assertEqual(old_user.id, old_user_id)
        self.assertFalse(UserProfile.objects.filter(user=old_user, organisation=self.test_organisation).exists())

    def test_delete_non_existing_profile_shows_error_message(self):
        """Test that requesting deletion of a non-existing profile ID renders an error message"""
        non_existing_id = 999999

        response = self.client.get(reverse("remove-profile", kwargs={"user_profile_id": non_existing_id}))

        self.assertEqual(response.status_code, 200)
        self.assertIn("This user no longer exists", response.context["error_message"]["paragraphs"][0])
        self.assertTrue(response.context["user_doesnt_exist"])

    def test_membership_removal_revokes_roles_as_the_requesting_lead(self):
        self.test_organisation.organisation_type = "mhclg"
        self.test_organisation.save(update_fields=["organisation_type"])
        operator = User.objects.create_superuser(username="deletion-role-operator", password=None)
        assignment = grant_role(self.target_profile.pk, UserRole.objects.get(code="mhclg_super_user").pk, operator)
        profile_id = self.target_profile.pk
        assignment_id = assignment.pk
        url = reverse("remove-profile", kwargs={"user_profile_id": profile_id})
        self.assertFalse(self.org_lead_user.has_perm("webcaf.delete_userprofilerole"))

        response = self.client.post(url, {"action": "confirm"})

        self.assertEqual(response.status_code, 302)
        self.assertFalse(UserProfile.objects.filter(pk=profile_id).exists())
        self.assertFalse(UserProfileRole.objects.filter(pk=assignment_id).exists())
        self.assertTrue(User.objects.filter(pk=self.target_user.pk).exists())
        history = UserProfileRole.history.filter(id=assignment_id)
        self.assertEqual(history.count(), 2)
        self.assertEqual(history.latest().history_type, "-")
        self.assertEqual(history.latest().history_user_id, self.org_lead_user.pk)
        self.assertEqual(history.latest().granted_by_id, operator.pk)
        self.assertEqual(history.latest().granted_at, assignment.granted_at)
        self.assertEqual(UserProfile.history.filter(id=profile_id).latest().history_user_id, self.org_lead_user.pk)

    def test_removing_a_missing_membership_returns_a_clear_error(self):
        response = self.client.post(
            reverse("remove-profile", kwargs={"user_profile_id": 999999}), {"action": "confirm"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The profile changed. Reload it before granting or removing roles.")

    def test_update_profile_with_existing_email_associates_existing_user_and_orphans_old(self):
        """
        When updating a profile with an email that matches an existing user,
        that existing user should be associated with the profile (and their name updated),
        and the old user should be orphaned.
        """
        # Create an existing user without a profile in this organisation
        existing_email = "existingother@bigorganisation.gov.uk"
        existing_user = User.objects.create_user(
            username=existing_email, email=existing_email, first_name="Existing", last_name="Other"
        )

        # Keep reference to old user
        old_user = self.target_user
        old_user_id = old_user.id

        new_first_name = "Updated"
        new_last_name = "Name"

        response = self.client.post(
            reverse("edit-profile", kwargs={"user_profile_id": self.target_profile.id}),
            data={
                "email": existing_email,
                "role": "organisation_lead",
                "action": "confirm",
                "first_name": new_first_name,
                "last_name": new_last_name,
            },
        )

        # Should redirect to success URL
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/view-profiles/")

        # Should not create a new user
        self.assertEqual(User.objects.filter(email=existing_email).count(), 1)

        # Existing user's name should be updated
        existing_user.refresh_from_db()
        self.assertEqual(existing_user.first_name, new_first_name)
        self.assertEqual(existing_user.last_name, new_last_name)

        # Profile should now be associated with the existing user
        self.target_profile.refresh_from_db()
        self.assertEqual(self.target_profile.user.id, existing_user.id)
        self.assertEqual(self.target_profile.role, "organisation_lead")

        # Old user should still exist but not be associated with any profile in this organisation
        old_user.refresh_from_db()
        self.assertEqual(old_user.id, old_user_id)
        self.assertFalse(UserProfile.objects.filter(user=old_user, organisation=self.test_organisation).exists())
