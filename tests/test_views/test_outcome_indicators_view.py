import parameterized
from django.test import Client
from django.urls import reverse

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.models import Assessment, UserProfile
from webcaf.webcaf.templatetags.form_extras import get_outcome_details, is_outcome_partially_complete


class OutcomeIndicatorsViewTests(BaseViewTest):
    @classmethod
    def setUpTestData(cls):
        BaseViewTest.setUpTestData()
        # Create a draft assessment for caf32 so the session can resolve it
        cls.assessment = Assessment.objects.create(
            system=cls.test_system,
            status="draft",
            assessment_period="25/26",
            review_type="peer_review",
            framework="caf32",
            caf_profile="baseline",
        )

        # URL name is added dynamically by the CAF32 router in AppConfig.ready()
        cls.url = reverse("caf32_indicators_A1.a")
        cls.confirmation_url = reverse("caf32_confirmation_A1.a")
        cls.objective_url = reverse("caf32_objective_A")

    def setUp(self):
        self.client = Client()
        # Login the user and set required session keys
        self.client.force_login(self.test_user)
        session = self.client.session
        session["current_profile_id"] = self.user_profile.id
        session["draft_assessment"] = {"assessment_id": self.assessment.id, "assessment_uid": str(self.assessment.uid)}
        session.save()

    @parameterized.parameterized.expand(
        [
            [
                {
                    "achieved_A1.a.5": False,
                    "achieved_A1.a.6": False,
                    "achieved_A1.a.7": False,
                    "achieved_A1.a.8": False,
                    "not-achieved_A1.a.1": True,
                    "not-achieved_A1.a.2": True,
                    "not-achieved_A1.a.3": True,
                    "not-achieved_A1.a.4": True,
                    "achieved_A1.a.5_comment": "",
                    "achieved_A1.a.6_comment": "",
                    "achieved_A1.a.7_comment": "",
                    "achieved_A1.a.8_comment": "",
                },
                "Not achieved",
            ],
            [
                {
                    "achieved_A1.a.5": True,
                    "achieved_A1.a.6": True,
                    "achieved_A1.a.7": True,
                    "achieved_A1.a.8": True,
                    "not-achieved_A1.a.1": False,
                    "not-achieved_A1.a.2": False,
                    "not-achieved_A1.a.3": False,
                    "not-achieved_A1.a.4": False,
                    "achieved_A1.a.5_comment": "Achieved comment one",
                    "achieved_A1.a.6_comment": "",
                    "achieved_A1.a.7_comment": "",
                    "achieved_A1.a.8_comment": "",
                },
                "Achieved",
            ],
        ]
    )
    def test_post_outcome_indicators_status(self, form_data, expected_outcome):
        """
        Tests the handling of outcome indicators status through a POST request.

        :param form_data:
            Dictionary containing form data to be submitted in the POST request.
            The keys and values represent specific outcomes and their statuses.

        :param expected_outcome:
            String representing the expected outcome status after processing the POST request.
            This can be either "Achieved" or "Not achieved".

        :return:
        """
        response = self.client.post(self.url, data=form_data, follow=True)
        self.assertEqual(response.redirect_chain[0][1], 302)
        self.assertEqual(response.redirect_chain[0][0], reverse("caf32_confirmation_A1.a"))
        self.assertRegex(response.content.decode(), rf"{expected_outcome}")
        # Confirm the database has recorded the information
        self.assessment.refresh_from_db()
        self.assertEqual(form_data, self.assessment.assessments_data["A1.a"]["indicators"])

    def test_save_only_with_empty_indicators_redirects_back_and_shows_draft_saved(self):
        response = self.client.post(
            self.url,
            data={"save_action": "save-only", "achieved_A1.a.5_comment": "Draft response"},
            follow=True,
        )

        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertContains(response, "Draft saved")
        self.assessment.refresh_from_db()
        self.assertEqual(
            self.assessment.assessments_data["A1.a"]["indicators"]["achieved_A1.a.5_comment"],
            "Draft response",
        )

    def test_saving_indicators_as_draft_marks_outcome_incomplete(self):
        response = self.client.post(
            self.url,
            data={
                "save_action": "save-only",
                "achieved_A1.a.5": True,
                "achieved_A1.a.5_comment": "Draft response",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.url)
        self.assessment.refresh_from_db()
        self.assertIs(self.assessment.assessments_data["A1.a"]["confirmation"]["draft"], True)
        self.assertFalse(get_outcome_details(self.assessment, "A1.a")["complete"])

        objective_response = self.client.get(self.objective_url)

        self.assertTemplateUsed(objective_response, "partials/principal_summary-list.html")
        self.assertInHTML(
            """<strong class="govuk-tag govuk-tag--blue govuk-!-margin-top-1">
                Incomplete
            </strong>""",
            objective_response.content.decode(),
        )

    def test_indicator_draft_is_only_cleared_after_confirmation_is_saved(self):
        self.client.post(
            self.url,
            data={"save_action": "save-only", "achieved_A1.a.5_comment": "Draft response"},
        )

        indicator_response = self.client.post(
            self.url,
            data={
                "achieved_A1.a.5": True,
                "achieved_A1.a.6": True,
                "achieved_A1.a.7": True,
                "achieved_A1.a.8": True,
                "not-achieved_A1.a.1": False,
                "not-achieved_A1.a.2": False,
                "not-achieved_A1.a.3": False,
                "not-achieved_A1.a.4": False,
                "achieved_A1.a.5_comment": "Final response",
                "achieved_A1.a.6_comment": "",
                "achieved_A1.a.7_comment": "",
                "achieved_A1.a.8_comment": "",
            },
        )

        self.assertEqual(indicator_response.status_code, 302)
        self.assertEqual(indicator_response["Location"], self.confirmation_url)
        self.assessment.refresh_from_db()
        self.assertIs(self.assessment.assessments_data["A1.a"]["confirmation"]["draft"], True)
        self.assertTrue(is_outcome_partially_complete(self.assessment, "A1.a"))

        confirmation_response = self.client.post(
            self.confirmation_url,
            data={
                "confirm_outcome": "confirm",
                "confirm_outcome_confirm_comment": "This is my valid summary",
            },
        )

        self.assertEqual(confirmation_response.status_code, 302)
        self.assessment.refresh_from_db()
        self.assertNotIn("draft", self.assessment.assessments_data["A1.a"]["confirmation"])
        self.assertFalse(is_outcome_partially_complete(self.assessment, "A1.a"))

    def test_can_save_multiple_drafts_then_continue_with_valid_indicators(self):
        first_draft = self.client.post(
            self.url,
            data={"save_action": "save-only", "achieved_A1.a.5_comment": "First draft"},
        )
        self.assertEqual(first_draft.status_code, 302)
        self.assertEqual(first_draft["Location"], self.url)
        self.assessment.refresh_from_db()
        self.assertEqual(
            self.assessment.assessments_data["A1.a"]["indicators"]["achieved_A1.a.5_comment"],
            "First draft",
        )

        second_draft = self.client.post(
            self.url,
            data={"save_action": "save-only", "achieved_A1.a.5_comment": "Second draft"},
        )
        self.assertEqual(second_draft.status_code, 302)
        self.assertEqual(second_draft["Location"], self.url)
        self.assessment.refresh_from_db()
        self.assertEqual(
            self.assessment.assessments_data["A1.a"]["indicators"]["achieved_A1.a.5_comment"],
            "Second draft",
        )

        form_data = {
            "achieved_A1.a.5": True,
            "achieved_A1.a.6": True,
            "achieved_A1.a.7": True,
            "achieved_A1.a.8": True,
            "not-achieved_A1.a.1": False,
            "not-achieved_A1.a.2": False,
            "not-achieved_A1.a.3": False,
            "not-achieved_A1.a.4": False,
            "achieved_A1.a.5_comment": "Final response",
            "achieved_A1.a.6_comment": "",
            "achieved_A1.a.7_comment": "",
            "achieved_A1.a.8_comment": "",
        }
        response = self.client.post(self.url, data=form_data)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.confirmation_url)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.assessments_data["A1.a"]["indicators"], form_data)

    def test_empty_indicators_without_save_only_shows_selection_error(self):
        response = self.client.post(self.url, data={})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select at least one statement")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.assessments_data, {})

    def test_cyber_advisor_does_not_save_indicator_data(self):
        cyber_advisor_profile = UserProfile.objects.get(role="cyber_advisor", organisation__name="Big organisation")
        self.client.force_login(cyber_advisor_profile.user)
        session = self.client.session
        session["current_profile_id"] = cyber_advisor_profile.id
        session["draft_assessment"] = {"assessment_id": self.assessment.id, "assessment_uid": str(self.assessment.uid)}
        session.save()

        original_data = {}
        self.assessment.assessments_data = original_data
        self.assessment.last_updated_by = None
        self.assessment.save()

        form_data = {
            "achieved_A1.a.5": True,
            "achieved_A1.a.6": True,
            "achieved_A1.a.7": True,
            "achieved_A1.a.8": True,
            "not-achieved_A1.a.1": False,
            "not-achieved_A1.a.2": False,
            "not-achieved_A1.a.3": False,
            "not-achieved_A1.a.4": False,
            "achieved_A1.a.5_comment": "Achieved comment one",
            "achieved_A1.a.6_comment": "",
            "achieved_A1.a.7_comment": "",
            "achieved_A1.a.8_comment": "",
        }
        response = self.client.post(self.url, data=form_data, follow=False)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.confirmation_url)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.assessments_data, original_data)
        self.assertIsNone(self.assessment.last_updated_by)

    def test_post_confirmation_with_no_summary(self):
        """
        Summary:
        This method tests the post confirmation functionality of an assessment.
        It sets up session data with a current profile and draft assessment,
        configures indicator data for the assessment, sends a POST request to confirm the outcome,
        and asserts the response status code and content.
        This scenario tests when the user does not enter summary, which is a validation error.
        :param client: HTTP client instance used to send requests
        :type client: object

        :param user_profiles: List of user profiles available in the system
        :type user_profiles: list

        :param assessment: Assessment object representing the draft assessment being confirmed
        :type assessment: object

        :param confirmation_url: URL for confirming the assessment outcome
        :type confirmation_url: str

        """
        # Setup the indicator data that should exist before the confirmation
        # indicator status will be calculated as not achieved as all not achieved statements are selected
        self.assessment.assessments_data = {
            "A1.a": {
                "indicators": {
                    "achieved_A1.a.5": False,
                    "not-achieved_A1.a.1": True,
                    "not-achieved_A1.a.2": True,
                    "achieved_A1.a.5_comment": "",
                }
            }
        }
        self.assessment.save()
        response = self.client.post(
            self.confirmation_url,
            data={"confirm_outcome": "confirm", "confirm_outcome_confirm_comment": ""},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Not achieved")
        self.assertRegex(response.content.decode(), r"Provide a contributing outcome summary")

    def test_save_only_confirmation_saves_incomplete_data_but_enforces_word_limit(self):
        self.assessment.assessments_data = {
            "A1.a": {
                "indicators": {
                    "achieved_A1.a.5": False,
                    "not-achieved_A1.a.1": True,
                    "not-achieved_A1.a.2": True,
                    "achieved_A1.a.5_comment": "",
                }
            }
        }
        self.assessment.save()

        draft_data = {"save_action": "save-only", "confirm_outcome_confirm_comment": ""}
        response = self.client.post(self.confirmation_url, data=draft_data)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.confirmation_url)
        self.assessment.refresh_from_db()
        saved_confirmation = self.assessment.assessments_data["A1.a"]["confirmation"]
        self.assertEqual(saved_confirmation["confirm_outcome"], "")
        self.assertEqual(saved_confirmation["confirm_outcome_confirm_comment"], "")
        self.assertIs(saved_confirmation["draft"], True)

        over_limit_data = {
            "save_action": "save-only",
            "confirm_outcome_confirm_comment": "word " * 1501,
        }
        response = self.client.post(self.confirmation_url, data=over_limit_data)

        self.assertEqual(response.status_code, 200)
        self.assertIn("confirm_outcome_confirm_comment", response.context["form"].errors)
        self.assessment.refresh_from_db()
        self.assertEqual(
            self.assessment.assessments_data["A1.a"]["confirmation"]["confirm_outcome_confirm_comment"],
            "",
        )

    def test_saving_confirmation_and_continuing_removes_draft_marker(self):
        self.assessment.assessments_data = {
            "A1.a": {
                "indicators": {
                    "achieved_A1.a.5": False,
                    "not-achieved_A1.a.1": True,
                    "not-achieved_A1.a.2": True,
                    "achieved_A1.a.5_comment": "",
                }
            }
        }
        self.assessment.save()

        draft_response = self.client.post(
            self.confirmation_url,
            data={"save_action": "save-only", "confirm_outcome_confirm_comment": ""},
        )
        self.assertEqual(draft_response.status_code, 302)
        self.assessment.refresh_from_db()
        self.assertIs(self.assessment.assessments_data["A1.a"]["confirmation"]["draft"], True)

        response = self.client.post(
            self.confirmation_url,
            data={
                "confirm_outcome": "confirm",
                "confirm_outcome_confirm_comment": "This is my valid summary",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assessment.refresh_from_db()
        self.assertNotIn("draft", self.assessment.assessments_data["A1.a"]["confirmation"])
        self.assertTrue(self.assessment.is_outcome_confirmed("A1.a"))
        self.assertFalse(self.assessment.is_outcome_confirmation_in_draft("A1.a"))

    @parameterized.parameterized.expand(
        [
            ("confirmed", "This is my summary", False, True, False),
            ("confirmed_draft", "This is my summary", True, False, True),
            ("unconfirmed", "", False, False, False),
            ("indicators_draft", "", True, False, True),
        ]
    )
    def test_outcome_details_and_partial_completion(
        self, _case, summary, in_draft, expected_complete, expected_partial
    ):
        self.assessment.assessments_data = {
            "A1.a": {
                "indicators": {
                    "achieved_A1.a.5": False,
                    "not-achieved_A1.a.1": True,
                    "not-achieved_A1.a.2": True,
                    "achieved_A1.a.5_comment": "",
                },
                "confirmation": {
                    "confirm_outcome": "confirm" if summary else "",
                    "confirm_outcome_confirm_comment": summary,
                    "draft": in_draft,
                },
            }
        }

        details = get_outcome_details(self.assessment, "A1.a")

        self.assertIs(details["complete"], expected_complete)
        self.assertEqual(details["outcome_status"], "Not achieved")
        self.assertIs(
            is_outcome_partially_complete(self.assessment, "A1.a"),
            expected_partial,
        )

    def test_save_and_continue_with_valid_confirmation_saves_and_redirects(self):
        self.assessment.assessments_data = {
            "A1.a": {
                "indicators": {
                    "achieved_A1.a.5": False,
                    "not-achieved_A1.a.1": True,
                    "not-achieved_A1.a.2": True,
                    "achieved_A1.a.5_comment": "",
                }
            }
        }
        self.assessment.save()
        form_data = {
            "confirm_outcome": "confirm",
            "confirm_outcome_confirm_comment": "This is my valid summary",
        }

        response = self.client.post(self.confirmation_url, data=form_data)

        self.assertEqual(response.status_code, 302)
        self.assertRegex(response["Location"], "/caf32/a-managing-security-risk/")
        self.assessment.refresh_from_db()
        saved_confirmation = self.assessment.assessments_data["A1.a"]["confirmation"]
        self.assertEqual(saved_confirmation["confirm_outcome"], "confirm")
        self.assertEqual(
            saved_confirmation["confirm_outcome_confirm_comment"],
            "This is my valid summary",
        )

    def test_post_confirmation_with_summary(self):
        """
        Sends a post-confirmation request to the server.
        This is the valid path and the confirmation details will be saved in the database.
        USer will be redirected to the objective summary page.
        :param summary: A brief summary of the confirmation request.
        :type summary: str

        :return:
        """
        self.assessment.assessments_data = {
            "A1.a": {
                "indicators": {
                    "achieved_A1.a.5": False,
                    "not-achieved_A1.a.1": True,
                    "not-achieved_A1.a.2": True,
                    "achieved_A1.a.5_comment": "",
                }
            }
        }
        self.assessment.save()
        form_data = {"confirm_outcome": "confirm", "confirm_outcome_confirm_comment": "This is my summary comment"}
        response = self.client.post(
            self.confirmation_url,
            data=form_data,
            follow=True,
        )
        self.assertEqual(
            response.redirect_chain[0][1],
            302,
        )
        self.assertRegex(response.redirect_chain[0][0], "/caf32/a-managing-security-risk/")
        # Confirm the database has recorded the information
        self.assessment.refresh_from_db()
        # We store the calculated outcome status along with the confirmation input
        self.assertEqual(
            {
                "outcome_status": "Not achieved",
                "outcome_status_message": "You have received this status because you have selected one or more not achieved IGP statements.",
            }
            | form_data,
            self.assessment.assessments_data["A1.a"]["confirmation"],
        )

    def test_only_users_in_the_organisation_can_modify(self):
        """
        User will get a 404 if they are not in the organisation's user profile
        :return:
        """

        # Assume the credentials of the same user role, but different organisation
        other_user_profile = UserProfile.objects.get(role=self.user_role, organisation__name="Medium organisation")
        self.client.force_login(other_user_profile.user)

        session = self.client.session
        session["current_profile_id"] = other_user_profile.id
        session["draft_assessment"] = {"assessment_id": self.assessment.id, "assessment_uid": str(self.assessment.uid)}
        session.save()

        form_data = {
            "achieved_A1.a.5": False,
            "not-achieved_A1.a.1": True,
            "achieved_A1.a.5_comment": "",
            "not-achieved_A1.a.1_comment": "Comment 1",
        }
        with self.assertLogs() as cm:
            response = self.client.post(self.url, data=form_data)
        self.assertEqual(response.status_code, 404)
        self.assertIn(
            f"WARNING:SessionUtil:Unable to retrieve assessment with id {self.assessment.id} for user {other_user_profile.user.id}",
            cm.output[0],
        )

    def test_indicator_label_has_a_prefix_when_there_are_duplicate_questions(self):
        """
        Checks if the indicator label includes a prefix when duplicate questions are present.

        This method sends a GET request to the specified URL and verifies that the HTML content contains an indicator label with the correct prefix.
        """
        response = self.client.get(reverse("caf32_indicators_A2.a"))
        response_content = response.content.decode("utf-8")
        self.assertInHTML(
            """<strong class="govuk-tag--grey govuk-!-font-size-16" data-ref="identical-to-partially-achieved-statement-1">
                identical to partially-achieved statement 1</strong>""",
            response_content,
        )
        self.assertInHTML(
            """<strong class="govuk-tag--grey govuk-!-font-size-16" data-ref="identical-to-achieved-statement-1">
                identical to achieved statement 1</strong>""",
            response_content,
        )
        self.assertInHTML(
            """<p class="govuk-body govuk-inset-text">
                    Where a 'partially achieved' statement is identical to an 'achieved' statement, your
                    response to the 'achieved' statement will be automatically applied.
                </p>""",
            response_content,
        )
