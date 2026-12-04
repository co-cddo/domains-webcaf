from unittest.mock import patch

from django.test import Client
from django.urls import reverse
from freezegun import freeze_time

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.models import Assessment, Configuration, Review


@freeze_time("2050-01-15 10:00:00")
class OutcomeStatusRenderingTests(BaseViewTest):
    @classmethod
    def setUpTestData(cls):
        BaseViewTest.setUpTestData()

        # Ensure a default configuration exists
        Configuration.objects.create(
            name="2050 Assessment Period",
            config_data={
                "current_assessment_period": "49/50",
                "assessment_period_end": "31 March 2050 11:59pm",
                "default_framework": "caf32",
            },
        )

        # Create an assessment with status "submitted" so it's picked up by
        # BaseReviewMixin
        cls.assessment = Assessment.objects.create(
            system=cls.test_system,
            status="submitted",
            assessment_period="49/50",
            review_type="independent_review",
            framework="caf32",
            caf_profile="baseline",
        )

        cls.assessment.assessments_data = {
            "A1.a": {
                "confirmation": {"outcome_status": "Achieved", "confirm_outcome_confirm_comment": "Summary comment"},
                "indicators": {},
            }
        }
        cls.assessment.save()

        # Create a review for this assessment
        cls.review = Review.objects.create(
            assessment=cls.assessment,
            last_updated_by=cls.test_user,
        )

        cls.url = reverse("review-outcome", kwargs={"pk": cls.review.pk, "objective_code": "A", "outcome_code": "A1.a"})

    def setUp(self):
        self.client = Client()
        # Use the cyber_advisor user from BaseViewTest's org_map
        self.assessor = self.org_map[self.organisation_name]["users"]["cyber_advisor"]
        self.assessor_profile = self.assessor.profiles.filter(role="cyber_advisor").first()
        self.client.force_login(self.assessor)
        session = self.client.session
        session["current_profile_id"] = self.assessor_profile.id
        session.save()

    @patch("webcaf.webcaf.caf.util.IndicatorStatusChecker.indicator_min_profile_requirement_met")
    def test_rendering_met_status(self, mock_met):
        # Setup mock to return ("Yes", "Achieved") for profile_met
        # Note: In the template, profile_met.0 is checked for "Not met"
        # If profile_met.0 != "Not met", it renders "Met"
        mock_met.return_value = ("Yes", "Achieved")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        # Check for line 78: <strong class="govuk-tag govuk-tag--green">Met</strong>
        self.assertContains(response, '<strong class="govuk-tag govuk-tag--green">Met</strong>', html=True)

    @patch("webcaf.webcaf.caf.util.IndicatorStatusChecker.indicator_min_profile_requirement_met")
    def test_rendering_not_met_status(self, mock_met):
        # Setup mock to return ("Not met", "Achieved") for profile_met
        mock_met.return_value = ("Not met", "Achieved")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        # Check for line 76: <strong class="govuk-tag govuk-tag--red">{{ profile_met.0
        # }}</strong>
        self.assertContains(response, '<strong class="govuk-tag govuk-tag--red">Not met</strong>', html=True)

    def test_save_only_submission_redirects_to_same_page_with_success_banner(self):
        response = self.client.post(
            self.url,
            {"save_action": "save-only", "review_comment": "Draft response"},
            follow=True,
        )

        self.assertRedirects(response, self.url)
        self.assertContains(response, "Draft saved")
        self.assertContains(response, 'class="govuk-notification-banner govuk-notification-banner--success"')

        self.review.refresh_from_db()
        self.assertEqual(self.review.get_outcome_review("A", "A1.a")["review_comment"], "Draft response")

    def test_save_only_saves_decision_when_all_indicators_and_review_comment_are_complete(self):
        response = self._post_save_only_with_indicators(
            {
                # Indicator needing a comment
                "achieved_A1.a.1": "yes",
                "achieved_A1.a.1_comment": "Alternative control",
                "achieved_A1.a.2": "no",
                "achieved_A1.a.2_comment": "",
                "review_decision": "achieved",
                "review_comment": "The evidence supports this decision.",
            },
            required_comments={"A1.a.1": "Explain alternative controls"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.url)
        self.review.refresh_from_db()
        saved_review = self.review.get_outcome_review("A", "A1.a")
        self.assertEqual(saved_review["review_decision"], "achieved")
        self.assertEqual(saved_review["achieved_A1.a.1"], "yes")
        self.assertEqual(saved_review["achieved_A1.a.2"], "no")
        self.assertEqual(saved_review["review_comment"], "The evidence supports this decision.")

    def test_save_only_does_not_save_decision_when_an_indicator_is_missing(self):
        response = self._post_save_only_with_indicators(
            {
                # Indicator needing a comment
                "achieved_A1.a.1": "yes",
                "achieved_A1.a.1_comment": "",
                "review_decision": "achieved",
                "review_comment": "The evidence supports this decision.",
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please answer all indicators and add a review comment")
        self.assertContains(response, "Achieved statement 2: Select yes or no")
        self.review.refresh_from_db()
        self.assertNotIn("review_decision", self.review.get_outcome_review("A", "A1.a"))

    def test_save_only_does_not_save_decision_when_an_indicator_value_is_empty(self):
        response = self._post_save_only_with_indicators(
            {
                "achieved_A1.a.1": "",
                "achieved_A1.a.1_comment": "",
                "achieved_A1.a.2": "no",
                "achieved_A1.a.2_comment": "",
                "review_decision": "achieved",
                "review_comment": "The evidence supports this decision.",
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Achieved statement 1: Select yes or no")
        self.review.refresh_from_db()
        self.assertNotIn("review_decision", self.review.get_outcome_review("A", "A1.a"))

    def test_save_only_does_not_save_decision_when_required_indicator_comment_is_missing(self):
        response = self._post_save_only_with_indicators(
            {
                "achieved_A1.a.1": "yes",
                "achieved_A1.a.1_comment": "",
                "achieved_A1.a.2": "no",
                "achieved_A1.a.2_comment": "",
                "review_decision": "achieved",
                "review_comment": "The evidence supports this decision.",
            },
            required_comments={1: "Explain alternative controls"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please answer all indicators and add a review comment")
        self.assertContains(response, "Achieved statement 1: Add comments on alternative controls or exemptions")
        self.review.refresh_from_db()
        self.assertNotIn("review_decision", self.review.get_outcome_review("A", "A1.a"))

    def test_save_only_does_not_save_decision_when_review_comment_is_missing(self):
        response = self._post_save_only_with_indicators(
            {
                "achieved_A1.a.1": "yes",
                "achieved_A1.a.1_comment": "",
                "achieved_A1.a.2": "no",
                "achieved_A1.a.2_comment": "",
                "review_decision": "achieved",
                "review_comment": "",
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please answer all indicators and add a review comment")
        self.assertContains(response, "Add comments to support your review")
        self.review.refresh_from_db()
        self.assertNotIn("review_decision", self.review.get_outcome_review("A", "A1.a"))

    def test_save_only_allows_incomplete_indicators_when_no_decision_is_submitted(self):
        response = self._post_save_only_with_indicators(
            {
                "achieved_A1.a.1": "yes",
                "review_comment": "Draft response",
            }
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.url)
        self.review.refresh_from_db()
        saved_review = self.review.get_outcome_review("A", "A1.a")
        # Decision should not be saved because not all indicators are complete,
        # but the comment should be saved
        self.assertEqual(saved_review.get("review_decision"), "")
        self.assertEqual(saved_review["review_comment"], "Draft response")

    def test_save_only_treats_an_empty_decision_as_no_decision(self):
        response = self._post_save_only_with_indicators(
            {
                "achieved_A1.a.1": "yes",
                "review_decision": "",
                "review_comment": "Draft response",
            }
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.url)
        self.review.refresh_from_db()
        saved_review = self.review.get_outcome_review("A", "A1.a")
        self.assertEqual(saved_review.get("review_decision"), "")
        self.assertEqual(saved_review["review_comment"], "Draft response")

    def test_save_only_without_decision_still_validates_indicator_choices(self):
        response = self._post_save_only_with_indicators(
            {
                "achieved_A1.a.1": "invalid",
                "review_decision": "",
                "review_comment": "Draft response",
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("achieved_A1.a.1", response.context["form"].errors)

    def test_save_only_without_decision_still_validates_review_comment_word_limit(self):
        response = self._post_save_only_with_indicators(
            {
                "review_decision": "",
                "review_comment": "word " * 1501,
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("review_comment", response.context["form"].errors)

    def test_save_only_without_changes_asks_user_to_select_input(self):
        response = self._post_save_only_with_indicators({"review_decision": ""})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select at least one statement")

    def test_save_as_draft_button_is_disabled_for_read_only_user(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        response = client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertRegex(
            response.content.decode(),
            r'(?s)<button[^>]*name="save_action" value="save-only"['
            r'^>]*disabled="disabled"'
            r'[^>]*aria-disabled="true"[^>]*>\s*Save as draft\s*</button>',
        )

    def _post_save_only_with_indicators(self, payload, required_comments=None):
        """
        Helper method to post data to the review outcome view with a "save-only" action.
        :param payload:
        :param required_comments:
        :return:
        """
        required_comments = required_comments or {}
        outcome = {
            "code": "A1.a",
            "title": "Test outcome",
            "indicators": {
                "achieved": {
                    "A1.a.1": {"description": "First indicator"},
                    "A1.a.2": {"description": "Second indicator"},
                },
            },
        }
        statements = {
            "indicators": {f"achieved_A1.a.{index}_comment": comment for index, comment in required_comments.items()}
            | {f"achieved_A1.a.{index}": True for index, comment in required_comments.items()},
        }
        with (
            patch.object(Assessment, "get_caf_outcome_by_id", return_value=outcome),
            patch.object(Assessment, "get_section_by_outcome_id", return_value=statements),
        ):
            return self.client.post(self.url, {"save_action": "save-only", **payload})
