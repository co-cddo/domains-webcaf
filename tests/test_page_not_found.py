import re

from django.contrib.auth.models import User
from django.http import Http404
from django.test import Client, override_settings
from django.urls import include, path, reverse

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.models import Assessment


def missing_page(request):
    raise Http404("Internal exception details must not be shown")


def missing_assessment(request):
    raise Assessment.DoesNotExist("Internal assessment details must not be shown")


urlpatterns = [
    path("public/test-missing-page/", missing_page),
    path("test-missing-assessment/", missing_assessment),
    path("", include("webcaf.urls")),
]


@override_settings(DEBUG=False, ENABLED_2FA=False, ROOT_URLCONF=__name__)
class PageNotFoundTest(BaseViewTest):
    def main_content(self, response):
        return re.search(r"<main\b[^>]*>(.*?)</main>", response.content.decode(), re.S).group(1)

    def assert_error_content(self, response):
        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, "404.html")
        self.assertContains(response, '<h1 class="govuk-heading-l">Page not found</h1>', html=True, status_code=404)
        for paragraph in [
            "If you typed the web address, check it is correct.",
            "If you pasted the web address, check you copied the whole address.",
            "If the web address is correct, or you selected a link or button, email "
            '<a href="mailto:caf@localdigital.gov.uk" class="govuk-link">caf@localdigital.gov.uk</a>.',
        ]:
            self.assertContains(response, f'<p class="govuk-body">{paragraph}</p>', html=True, status_code=404)
        self.assertNotContains(response, "webcaf@dsit.gov.uk", status_code=404)
        self.assertNotContains(response, "Internal exception details", status_code=404)
        self.assertNotContains(response, "Internal assessment details", status_code=404)

    def test_anonymous_unknown_urls_show_start_page_link(self):
        for url in ["/no-such-page/", "/no-such-page", "/public/no-such-page/", "/my-account/no-such-page/"]:
            with self.subTest(url=url):
                response = self.client.get(url)

                self.assert_error_content(response)
                main = self.main_content(response)
                self.assertIn(f'href="{reverse("index")}" class="govuk-link">Go to the start page</a>', main)
                self.assertNotIn("Go to your dashboard", main)
                self.assertNotIn(url, main)
                self.assertNotContains(response, "govuk-service-navigation__list", status_code=404)
                self.assertNotIn("Location", response)

    def test_signed_in_roles_see_dashboard_link_and_reach_their_dashboard(self):
        for role in ["organisation_lead", "organisation_user", "cyber_advisor", "assessor", "reviewer"]:
            with self.subTest(role=role):
                client, _ = self._login_with_role(role, self.test_organisation)

                response = client.get("/no-such-page/")

                self.assert_error_content(response)
                main = self.main_content(response)
                self.assertIn(f'href="{reverse("my-account")}" class="govuk-link">Go to your dashboard</a>', main)
                self.assertNotIn("Go to the start page", main)
                self.assertFalse(any(item["active"] for item in response.context["items"]))
                dashboard = client.get(reverse("my-account"), follow=True)
                self.assertEqual(dashboard.status_code, 200)
                expected = "review-list" if role in ["assessor", "reviewer"] else "my-account"
                self.assertEqual(dashboard.wsgi_request.resolver_match.view_name, expected)

    def test_start_page_destination_is_public(self):
        response = self.client.get(reverse("index"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "index.html")

    def test_views_raising_http404_use_the_same_page(self):
        self.assert_error_content(self.client.get("/public/test-missing-page/"))

    def test_missing_assessment_uses_the_same_page(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        self.assert_error_content(client.get("/test-missing-assessment/"))

    def test_post_indicators_with_a_missing_assessment_uses_the_same_page(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)
        self.assertFalse(Assessment.objects.filter(pk=999999).exists())
        session = client.session
        session["draft_assessment"] = {"assessment_id": 999999}
        session.save()

        for framework in ["caf32", "caf40"]:
            with self.subTest(framework=framework):
                response = client.post(reverse(f"{framework}_indicators_A1.a"), {"not-achieved_A1.a.1": True})

                self.assert_error_content(response)
                main = self.main_content(response)
                self.assertIn(f'href="{reverse("my-account")}" class="govuk-link">Go to your dashboard</a>', main)
                self.assertNotIn("Go to the start page", main)
                self.assertNotContains(response, "Requested assessment could not be found.", status_code=404)

    def test_post_indicators_for_another_organisation_uses_the_same_page_without_saving(self):
        other_organisation = self.org_map["Medium organisation"]["organisation"]
        client, _ = self._login_with_role("organisation_lead", other_organisation)

        for framework, assessment_period in [("caf32", "25/26"), ("caf40", "26/27")]:
            with self.subTest(framework=framework):
                assessment = Assessment.objects.create(
                    system=self.test_system,
                    status="draft",
                    assessment_period=assessment_period,
                    review_type="peer_review",
                    framework=framework,
                    caf_profile="baseline",
                    assessments_data={},
                )
                session = client.session
                session["draft_assessment"] = {"assessment_id": assessment.pk}
                session.save()

                response = client.post(reverse(f"{framework}_indicators_A1.a"), {"not-achieved_A1.a.1": True})

                self.assert_error_content(response)
                self.assertIn("Go to your dashboard", self.main_content(response))
                assessment.refresh_from_db()
                self.assertEqual(assessment.assessments_data, {})
                self.assertIsNone(assessment.last_updated_by)

    def test_first_signed_in_request_resolves_the_profile_on_the_error_page(self):
        _, profile = self._login_with_role("organisation_lead", self.test_organisation)
        client = Client()
        client.force_login(profile.user)
        self.assertNotIn("current_profile_id", client.session)

        response = client.get("/no-such-page/")

        self.assert_error_content(response)
        self.assertEqual(client.session["current_profile_id"], profile.id)
        self.assertContains(response, f"&middot; {profile.organisation.name}", status_code=404)

    def test_signed_in_user_without_a_profile_can_view_the_error_page(self):
        user = User.objects.create_user(username="no-profile@example.gov.uk")
        self.client.force_login(user)

        response = self.client.get("/no-such-page/")

        self.assert_error_content(response)
        self.assertIn("Go to your dashboard", self.main_content(response))

    def test_shared_layout_and_title_are_preserved(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)
        for browser in [self.client, client]:
            with self.subTest(authenticated=browser is client):
                response = browser.get("/no-such-page/")

                for partial in ["layout/header.html", "layout/service_navigation.html", "layout/footer.html"]:
                    self.assertTemplateUsed(response, partial, count=1)
                self.assertContains(
                    response,
                    "<title>Page not found  - Assess and manage your council&#x27;s cyber resilience - GOV.UK</title>",
                    status_code=404,
                )

    def test_error_responses_are_not_cached(self):
        response = self.client.get("/no-such-page/")

        self.assertEqual(response.status_code, 404)
        self.assertIn("no-store", response["Cache-Control"])

    def test_head_to_an_unknown_url_returns_404_without_a_body(self):
        response = self.client.head("/no-such-page/")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.content, b"")

    def test_protected_page_still_requires_login(self):
        response = self.client.get(reverse("my-account"))

        self.assertRedirects(response, reverse("one_login:login"), fetch_redirect_response=False)

    def test_missing_trailing_slash_redirects_to_the_protected_canonical_url(self):
        response = self.client.get(reverse("my-account").rstrip("/"))

        self.assertRedirects(response, reverse("my-account"), status_code=301, fetch_redirect_response=False)
        self.assertRedirects(self.client.get(response.url), reverse("one_login:login"), fetch_redirect_response=False)

    @override_settings(ENABLED_2FA=True)
    def test_existing_pages_still_require_2fa_but_unknown_urls_do_not(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        self.assert_error_content(client.get("/no-such-page/"))
        self.assertRedirects(
            client.get(reverse("my-account")), reverse("verify-2fa-token"), fetch_redirect_response=False
        )
