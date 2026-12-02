from django.conf import settings
from django.contrib.auth.models import User
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.models import UserProfile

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

    def test_header_has_no_navigation_or_person(self):
        response = self.client.get(reverse("index"))

        self.assertNotContains(response, "govuk-service-navigation__list")
        self.assertNotContains(response, "Dashboard")
        self.assertNotContains(response, "webcaf-signed-in-as")

    def test_old_govassure_header_is_gone(self):
        response = self.client.get(reverse("index"))

        self.assertNotContains(response, "UK Government Security")
        self.assertNotContains(response, 'href="https://security.gov.uk"')

    def test_error_page_without_a_request_still_shows_the_service_name(self):
        # Django renders the 500 page with no request, so nothing may depend on one.
        html = render_to_string("500.html")

        self.assertIn(SERVICE_NAME, html)
        self.assertNotIn("govuk-service-navigation__list", html)
        self.assertNotIn("webcaf-signed-in-as", html)


class SignedInLayoutTest(BaseViewTest):
    ALL_SECTIONS = [
        ("Dashboard", "my-account"),
        ("Services and systems", "view-systems"),
        ("Assessments", "view-draft-assessments"),
        ("Improvement plan", "tip:list"),
        ("People", "view-profiles"),
    ]

    def navigation(self, response):
        return [(item["label"], item["url"]) for item in response.context["items"]]

    def current_sections(self, response):
        return [item["label"] for item in response.context["items"] if item["active"]]

    def test_header_has_the_service_name_and_the_navigation(self):
        client, _ = self._login_with_role("cyber_advisor", self.test_organisation)

        response = client.get(reverse("my-account"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-label="GOV.UK"')
        self.assertContains(response, SERVICE_NAME)
        self.assertEqual(self.navigation(response), [(label, reverse(name)) for label, name in self.ALL_SECTIONS])
        for label, name in self.ALL_SECTIONS:
            self.assertContains(response, f'href="{reverse(name)}"')
            self.assertContains(response, label)

    def test_each_section_opens_its_existing_page(self):
        client, _ = self._login_with_role("cyber_advisor", self.test_organisation)

        for label, name in self.ALL_SECTIONS:
            with self.subTest(section=label):
                self.assertEqual(client.get(reverse(name)).status_code, 200)

    def test_sign_out_uses_the_existing_sign_out(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        response = client.get(reverse("my-account"))

        self.assertContains(response, f'<form method="post" action="{reverse("logout")}">')
        self.assertContains(response, "Sign out")

    def test_old_navigation_items_are_gone(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        response = client.get(reverse("view-profiles"))

        self.assertNotContains(response, "Guidance")
        self.assertNotContains(response, "Logout")

    def test_navigation_only_shows_what_the_person_may_use(self):
        expected = {
            "cyber_advisor": ["Dashboard", "Services and systems", "Assessments", "Improvement plan", "People"],
            "organisation_lead": ["Dashboard", "Assessments", "Improvement plan", "People"],
            "organisation_user": ["Dashboard", "Assessments", "Improvement plan"],
        }
        for role, labels in expected.items():
            with self.subTest(role=role):
                client, _ = self._login_with_role(role, self.test_organisation)

                response = client.get(reverse("my-account"))

                self.assertEqual([label for label, _ in self.navigation(response)], labels)

    def test_every_section_shown_can_be_opened(self):
        # The navigation and the pages must agree: nothing shown leads to a refusal.
        for role in ["cyber_advisor", "organisation_lead", "organisation_user"]:
            client, _ = self._login_with_role(role, self.test_organisation)
            for label, url in self.navigation(client.get(reverse("my-account"))):
                with self.subTest(role=role, section=label):
                    self.assertEqual(client.get(url).status_code, 200)

    def test_signed_in_without_a_profile_sees_the_dashboard_only(self):
        user = User.objects.create(username="noprofile2@example.gov.uk", email="noprofile2@example.gov.uk")
        self.client.force_login(user)

        response = self.client.get(reverse("index"))

        self.assertEqual([item["label"] for item in response.context["items"]], ["Dashboard"])

    def test_current_section_is_marked(self):
        client, profile = self._login_with_role("organisation_lead", self.test_organisation)

        on_dashboard = client.get(reverse("my-account"))
        on_people = client.get(reverse("view-profiles"))
        on_a_page_outside_the_sections = client.get(reverse("my-organisation", kwargs={"id": profile.id}))

        self.assertEqual(self.current_sections(on_dashboard), ["Dashboard"])
        self.assertEqual(self.current_sections(on_people), ["People"])
        self.assertContains(on_people, "govuk-service-navigation__item--active", count=1)
        self.assertContains(
            on_people, '<strong class="govuk-service-navigation__active-fallback">People</strong>', html=True
        )
        self.assertEqual(self.current_sections(on_a_page_outside_the_sections), [])

    def test_a_section_stays_current_on_its_inner_pages(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        on_add_a_person = client.get(reverse("create-new-profile"))
        on_submitted_assessments = client.get(reverse("view-submitted-assessments"))

        self.assertEqual(self.current_sections(on_add_a_person), ["People"])
        self.assertEqual(self.current_sections(on_submitted_assessments), ["Assessments"])

    def test_shows_the_persons_name_and_organisation(self):
        client, profile = self._login_with_role("organisation_lead", self.test_organisation)
        profile.user.first_name = "Jo"
        profile.user.last_name = "Hart"
        profile.user.save()

        response = client.get(reverse("my-account"))

        self.assertContains(response, "Jo Hart &middot; Big organisation")

    def test_falls_back_to_the_email_when_the_person_has_no_name(self):
        client, profile = self._login_with_role("organisation_lead", self.test_organisation)

        response = client.get(reverse("my-account"))

        self.assertContains(response, f"{profile.user.email} &middot; Big organisation")

    def test_shows_the_organisation_of_the_active_profile(self):
        # One person, two organisations: the header follows the profile in use.
        client, profile = self._login_with_role("organisation_lead", self.test_organisation)
        other_organisation = self.org_map["Medium organisation"]["organisation"]
        other_profile = UserProfile.objects.create(
            user=profile.user, organisation=other_organisation, role="organisation_lead"
        )
        session = client.session
        session["current_profile_id"] = other_profile.id
        session.save()

        response = client.get(reverse("my-account"))

        self.assertContains(response, "&middot; Medium organisation")
        self.assertNotContains(response, "&middot; Big organisation")

    def test_signed_in_without_a_profile_shows_the_name_only(self):
        user = User.objects.create(username="noprofile@example.gov.uk", email="noprofile@example.gov.uk")
        self.client.force_login(user)

        response = self.client.get(reverse("index"))

        self.assertContains(response, "noprofile@example.gov.uk")
        self.assertNotContains(response, "&middot;")


ALL_FOOTER_LINKS_ON = {"FOOTER_ACCESSIBILITY_STATEMENT_ENABLED": True, "FOOTER_PRIVACY_NOTICE_ENABLED": True}


class FooterTest(BaseViewTest):
    def footer_of(self, response):
        html = response.content.decode()
        return html[html.index('<footer class="govuk-footer">') : html.index("</footer>")]

    def footer_links(self, response):
        return [(link["label"], link["url"]) for link in response.context["links"]]

    def test_only_get_help_and_cookies_show_by_default(self):
        response = self.client.get(reverse("index"))
        footer = self.footer_of(response)

        self.assertEqual(self.footer_links(response), [("Get help", reverse("help")), ("Cookies", reverse("cookies"))])
        self.assertEqual(footer.count("govuk-footer__inline-list-item"), 2)
        self.assertNotIn("Accessibility statement", footer)
        self.assertNotIn("Privacy notice", footer)

    def test_each_flag_switches_on_its_own_link(self):
        with self.settings(FOOTER_ACCESSIBILITY_STATEMENT_ENABLED=True):
            labels = [label for label, _ in self.footer_links(self.client.get(reverse("index")))]
            self.assertEqual(labels, ["Get help", "Cookies", "Accessibility statement"])

        with self.settings(FOOTER_PRIVACY_NOTICE_ENABLED=True):
            labels = [label for label, _ in self.footer_links(self.client.get(reverse("index")))]
            self.assertEqual(labels, ["Get help", "Cookies", "Privacy notice"])

    def test_all_four_links_show_in_order_when_both_flags_are_on(self):
        with self.settings(**ALL_FOOTER_LINKS_ON):
            response = self.client.get(reverse("index"))

        self.assertEqual(
            self.footer_links(response),
            [
                ("Get help", reverse("help")),
                ("Cookies", reverse("cookies")),
                ("Accessibility statement", reverse("accessibility")),
                ("Privacy notice", reverse("privacy")),
            ],
        )
        footer = self.footer_of(response)
        for label, url in self.footer_links(response):
            self.assertIn(f'<a class="govuk-footer__link" href="{url}">{label}</a>', footer)

    def test_flags_are_off_unless_the_environment_sets_them(self):
        self.assertFalse(settings.FOOTER_ACCESSIBILITY_STATEMENT_ENABLED)
        self.assertFalse(settings.FOOTER_PRIVACY_NOTICE_ENABLED)

    def test_footer_has_the_crown_licence_and_copyright(self):
        footer = self.footer_of(self.client.get(reverse("index")))

        self.assertIn("govuk-footer__crown", footer)
        self.assertIn("Open Government Licence v3.0", footer)
        self.assertIn("© Crown copyright", footer)
        self.assertNotIn("Data usage policy", footer)

    def test_footer_is_the_same_signed_in_and_signed_out(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        for flags in [{}, ALL_FOOTER_LINKS_ON]:
            with self.subTest(flags=flags), self.settings(**flags):
                signed_out = self.footer_of(self.client.get(reverse("index")))
                signed_in = self.footer_of(client.get(reverse("my-account")))

                self.assertEqual(signed_out, signed_in)

    def test_footer_shows_on_the_error_page_rendered_without_a_request(self):
        html = render_to_string("500.html")

        self.assertIn("Get help", html)
        self.assertIn("Cookies", html)

    def test_footer_pages_open(self):
        for url_name in ["help", "cookies", "accessibility", "privacy"]:
            with self.subTest(page=url_name):
                self.assertEqual(self.client.get(reverse(url_name)).status_code, 200)
