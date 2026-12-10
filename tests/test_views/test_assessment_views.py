import json
from pathlib import Path

from django.urls import reverse
from freezegun import freeze_time

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.models import Assessment, Configuration


class SetupAssessmentTestData(BaseViewTest):
    @classmethod
    def setUpTestData(cls):
        BaseViewTest.setUpTestData()
        cls.create_assessment_url = reverse("create-draft-assessment")
        cls.create_system_url = reverse("create-draft-assessment-system")
        cls.create_profile_url = reverse("create-draft-assessment-profile")
        cls.create_review_type_url = reverse("create-draft-assessment-choose-review-type")

    def setUp(self):
        # login to authenticate test user (org lead)
        self.test_user = self.org_map["Big organisation"]["users"]["organisation_lead"]
        self.user_profile = self.test_user.profiles.first()
        self.client, _ = self._login_with_role("organisation_lead", self.org_map["Big organisation"]["organisation"])


class TestCreateAssessmentViews(SetupAssessmentTestData):
    @freeze_time("2050-01-15 10:00:00")
    def test_create_assessment_context_uses_banner_display_until(self):
        # Need to relogin here due to the freeze time as the session gets invalidated due to the time switch
        self.client, _ = self._login_with_role("organisation_lead", self.org_map["Big organisation"]["organisation"])
        Configuration.objects.create(
            name="2050 Assessment Period",
            config_data={
                "current_assessment_period": "49/50",
                "assessment_period_end": "30 June 2050 06:30am",
                "default_framework": "caf32",
                "banner_display_until": "31 March 2050 11:59pm",
            },
        )
        session = self.client.session
        session["draft_assessment"] = {}
        session.save()

        response = self.client.get(self.create_assessment_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["cutoff_time"], "11:59pm")
        self.assertEqual(response.context["cutoff_date"], "31 March 2050")

    def test_create_system(self):
        response = self.client.get(self.create_system_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "caf/assessment/system-details.html")

    def test_create_profile(self):
        response = self.client.get(self.create_profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "caf/assessment/assessment-profile.html")

    def test_create_review_type(self):
        response = self.client.get(self.create_review_type_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "assessment/choose-review-type.html")

    def test_profile_baseline(self):
        """test selection of baseline caf profile, results in simply returning to the draft asssessment page"""

        # populate the session with required values for test case
        session = self.client.session
        session["draft_assessment"] = {"system": self.test_system.id}

        session.save()

        # form data
        valid_data = {"caf_profile": "baseline"}
        response = self.client.post(self.create_profile_url, valid_data)

        # The Assessment will not be saved outside the session, as all of system profile and review must be complete first
        # we do not expect to have prepopulated review type in this scenario
        self.assertEqual(
            self.client.session["draft_assessment"], {"system": self.test_system.id, "caf_profile": "baseline"}
        )
        # We should also be redirected to the review page to be shown this review type is mandatory for an enhanced profile
        self.assertRedirects(response, self.create_assessment_url)

    def test_profile_enhanced(self):
        """test selection of enhanced caf profile, that completes section 1, results an independent review type"""

        # populate the session with required values for test case
        session = self.client.session
        session["draft_assessment"] = {"system": self.test_system.id}
        session["current_profile_id"] = self.user_profile.id
        session.save()

        # form data
        valid_data = {"caf_profile": "enhanced"}
        response = self.client.post(self.create_profile_url, valid_data, follow=True)

        # we can now test that submission of the profile form has created the correct reviewtype in
        # the assessment
        assessment = Assessment.objects.get(uid=response.context_data["draft_assessment"]["assessment_uid"])
        self.assertEqual(assessment.review_type, "independent")
        edit_review_type_url = reverse(
            "edit-draft-assessment-choose-review-type", kwargs={"assessment_uid": assessment.uid}
        )

        # We should also be redirected to the review page to be shown this review type is mandatory for an enhanced profile
        self.assertRedirects(response, edit_review_type_url)


class TestEditAssessmentViews(SetupAssessmentTestData):
    def setUp(self):
        super().setUp()
        self.assessment = Assessment.objects.create(
            system=self.test_system,
            status="draft",
            assessment_period="25/26",
            review_type="peer_review",
            framework="caf32",
            caf_profile="baseline",
        )
        self.edit_assessment_url = reverse("edit-draft-assessment", kwargs={"assessment_uid": self.assessment.uid})
        self.edit_system_url = reverse("edit-draft-assessment-system", kwargs={"assessment_uid": self.assessment.uid})
        self.edit_profile_url = reverse("edit-draft-assessment-profile", kwargs={"assessment_uid": self.assessment.uid})
        self.edit_review_type_url = reverse(
            "edit-draft-assessment-choose-review-type", kwargs={"assessment_uid": self.assessment.uid}
        )

    def test_edit_system(self):
        response = self.client.get(self.edit_system_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "caf/assessment/system-details.html")

    def test_edit_profile(self):
        response = self.client.get(self.create_profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "caf/assessment/assessment-profile.html")

    def test_edit_review_type(self):
        response = self.client.get(self.create_review_type_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "assessment/choose-review-type.html")

    def test_edit_completed_profile_to_enhanced(self):
        """
        this tests the scenario where the assessment was initially created as a baseline
        profile not with independent review, that is then changed to enhanced so we expect
        the review type to be automatically set to independent
        """
        # populate the session with required values for test case
        session = self.client.session
        session["draft_assessment"] = {
            "system": self.assessment.system.id,
            "review_type": self.assessment.review_type,
            "assessment_id": self.assessment.id,
            "assessment_uid": str(self.assessment.uid),
        }
        session["current_profile_id"] = self.user_profile.id
        session.save()

        # form data
        valid_data = {"caf_profile": "enhanced"}
        response = self.client.post(self.edit_profile_url, valid_data)
        assessment = Assessment.objects.get(id=self.assessment.id)
        self.assertEqual(assessment.review_type, "independent")
        self.assertRedirects(response, self.edit_review_type_url)

    def test_draft_outcome_confirmation_prevents_self_assessment_submission(self):
        fixture_path = Path(__file__).resolve().parents[2] / "features/data/alice_completed_assessment.json"
        with fixture_path.open() as fixture_file:
            assessments_data = json.load(fixture_file)
        assessments_data["A1.a"]["confirmation"]["draft"] = True
        self.assessment.assessments_data = assessments_data
        self.assessment.save()

        response = self.client.get(self.edit_assessment_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Complete the full self-assessment")
        self.assertContains(response, "Cannot start yet")
        self.assertNotRegex(
            response.content.decode(),
            r"(?is)<a\b[^>]*>(?:(?!</a>).)*Complete the full self-assessment(?:(?!</a>).)*</a>",
        )

    @freeze_time("2050-01-15 10:00:00")
    def test_edit_assessment_context_contains_correct_assessment_period_and_cutoff_values(self):
        """
        Test that EditAssessmentView context contains correct values for:
        - current_assessment_period
        - cutoff_time
        - cutoff_date

        Uses freezegun to set the current date to 2050 to avoid clashes with existing data.
        """
        # Create a configuration for the 2050 assessment period
        Configuration.objects.create(
            name="2050 Assessment Period",
            config_data={
                "current_assessment_period": "49/50",
                "assessment_period_end": "31 March 2050 11:59pm",
                "default_framework": "caf32",
                "banner_display_until": "31 March 2050 11:59pm",
            },
        )

        # Create a draft assessment for the 2050 period
        assessment_2050 = Assessment.objects.create(
            system=self.test_system,
            status="draft",
            assessment_period="49/50",
            review_type="peer_review",
            framework="caf32",
            caf_profile="baseline",
        )

        edit_url = reverse("edit-draft-assessment", kwargs={"assessment_uid": assessment_2050.uid})

        # login to authenticate test user
        self.client.force_login(self.test_user)
        session = self.client.session
        session["current_profile_id"] = self.user_profile.id
        session.save()

        # Make the GET request
        response = self.client.get(edit_url)

        # Assert the response is successful
        self.assertEqual(response.status_code, 200)

        # Verify context contains the expected values
        self.assertIn("current_assessment_period", response.context)
        self.assertIn("cutoff_time", response.context)
        self.assertIn("cutoff_date", response.context)

        # Check the actual values match what we set in the configuration
        self.assertEqual(response.context["current_assessment_period"], "49/50")
        self.assertEqual(response.context["cutoff_time"], "11:59pm")
        self.assertEqual(response.context["cutoff_date"], "31 March 2050")
