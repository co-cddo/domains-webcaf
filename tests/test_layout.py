from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from tests.test_views.base_view_test import BaseViewTest

SERVICE_NAME = "Assess and manage your council&#x27;s cyber resilience"


class SignedOutLayoutTest(TestCase):
    def test_header_has_the_govuk_logo_and_the_service_name_only(self):
        response = self.client.get(reverse("index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            '<a href="https://www.gov.uk" class="govuk-header__link govuk-header__link--homepage">',
            html=False,
        )
        self.assertContains(response, 'aria-label="GOV.UK"')
        self.assertContains(response, f'<a href="/" class="govuk-service-navigation__link">{SERVICE_NAME}</a>')

    def test_header_has_no_navigation(self):
        response = self.client.get(reverse("index"))

        self.assertNotContains(response, "govuk-service-navigation__list")
        self.assertNotContains(response, "My account")

    def test_old_govassure_header_is_gone(self):
        response = self.client.get(reverse("index"))

        self.assertNotContains(response, "UK Government Security")
        self.assertNotContains(response, 'href="https://security.gov.uk"')

    def test_footer_is_shown(self):
        response = self.client.get(reverse("index"))

        self.assertContains(response, '<footer class="govuk-footer">')
        self.assertContains(response, "Open Government Licence v3.0")

    def test_error_page_without_a_request_still_shows_the_service_name(self):
        # Django renders the 500 page with no request, so nothing may depend on one.
        html = render_to_string("500.html")

        self.assertIn(SERVICE_NAME, html)
        self.assertNotIn("govuk-service-navigation__list", html)


class SignedInLayoutTest(BaseViewTest):
    def test_header_has_the_service_name_and_the_navigation(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        response = client.get(reverse("my-account"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-label="GOV.UK"')
        self.assertContains(response, SERVICE_NAME)
        self.assertContains(response, "govuk-service-navigation__list")
        self.assertContains(response, f'action="{reverse("logout")}"')

    def test_current_section_is_marked(self):
        client, profile = self._login_with_role("organisation_lead", self.test_organisation)

        on_my_account = client.get(reverse("my-account"))
        elsewhere = client.get(reverse("my-organisation", kwargs={"id": profile.id}))

        self.assertEqual(elsewhere.status_code, 200)

        self.assertContains(on_my_account, "govuk-service-navigation__item--active")
        self.assertContains(on_my_account, 'aria-current="true"')
        self.assertNotContains(elsewhere, "govuk-service-navigation__item--active")
