import os
import re
import runpy
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.template.loader import render_to_string
from django.test import Client, TestCase
from django.urls import reverse

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.models import Assessment, UserProfile
from webcaf.webcaf.utils.navigation import NAVIGATION_ITEMS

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

    def test_sign_out_button_works_with_csrf_checks_on(self):
        # Submit the rendered form as a browser would: a missing token would be refused with a 403.
        _, profile = self._login_with_role("organisation_lead", self.test_organisation)
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(profile.user)
        html = browser.get(reverse("my-account")).content.decode()
        form = re.search(r'<form method="post" action="/logout/">(.*?)</form>', html, re.S).group(1)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form).group(1)

        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse("logout")).status_code, 403)
        response = browser.post(reverse("logout"), {"csrfmiddlewaretoken": token})

        self.assertEqual(response.status_code, 302)
        self.assertNotIn("_auth_user_id", browser.session)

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

    def test_navigation_follows_the_permission_checks(self):
        # The navigation asks PermissionUtil; it does not keep its own list of roles.
        client, _ = self._login_with_role("organisation_user", self.test_organisation)
        checks = [
            "current_user_can_view_systems",
            "current_user_can_view_assessments",
            "current_user_can_view_tips",
            "current_user_can_view_users",
        ]

        with patch.multiple("webcaf.webcaf.utils.permission.PermissionUtil", **{c: lambda p: True for c in checks}):
            allowed = [label for label, _ in self.navigation(client.get(reverse("my-account")))]
        with patch.multiple("webcaf.webcaf.utils.permission.PermissionUtil", **{c: lambda p: False for c in checks}):
            refused = [label for label, _ in self.navigation(client.get(reverse("my-account")))]

        self.assertEqual(allowed, ["Dashboard", "Services and systems", "Assessments", "Improvement plan", "People"])
        self.assertEqual(refused, ["Dashboard"])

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

    def test_assessments_stays_current_inside_an_assessment(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)
        assessment = Assessment.objects.create(
            system=self.test_system,
            status="draft",
            assessment_period="25/26",
            review_type="peer_review",
            framework="caf32",
            caf_profile="baseline",
        )

        for url in [
            reverse("create-draft-assessment"),
            reverse("edit-draft-assessment", args=[assessment.id]),
            reverse("edit-draft-assessment-profile", args=[assessment.id]),
        ]:
            with self.subTest(url=url):
                response = client.get(url)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.current_sections(response), ["Assessments"])

    def test_the_caf_question_pages_belong_to_assessments(self):
        # These pages are named by the CAF routers when the app starts.
        sections = {item.label: item for item in NAVIGATION_ITEMS}
        for view_name in [
            "caf32_objective_A",
            "caf40_principle_A1",
            "caf40_indicators_A1.a",
            "caf32_confirmation_B2.c",
        ]:
            with self.subTest(view_name=view_name):
                self.assertEqual(
                    [label for label, item in sections.items() if item.is_current(view_name)], ["Assessments"]
                )

    def test_aria_current_is_page_on_the_section_page_and_true_inside_it(self):
        client, _ = self._login_with_role("organisation_lead", self.test_organisation)

        on_people = client.get(reverse("view-profiles")).content.decode()
        on_add_a_person = client.get(reverse("create-new-profile")).content.decode()

        self.assertIn(f'href="{reverse("view-profiles")}" aria-current="page"', on_people)
        self.assertIn(f'href="{reverse("view-profiles")}" aria-current="true"', on_add_a_person)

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

    def test_name_and_organisation_are_escaped(self):
        client, profile = self._login_with_role("organisation_lead", self.test_organisation)
        profile.user.first_name = "<b>Jo</b>"
        profile.user.save()
        profile.organisation.name = "<i>Big</i> organisation"
        profile.organisation.save()

        response = client.get(reverse("my-account"))

        self.assertContains(response, "&lt;b&gt;Jo&lt;/b&gt;")
        self.assertContains(response, "&lt;i&gt;Big&lt;/i&gt; organisation")
        self.assertNotContains(response, "<b>Jo</b>")
        self.assertNotContains(response, "<i>Big</i>")

    def test_a_section_page_opens_as_the_first_request_without_a_session_profile(self):
        # The profile is chosen before the page checks permissions, so a signed-in
        # person can go straight to a section without visiting the Dashboard first.
        first_pages = {
            "cyber_advisor": ["view-systems", "view-draft-assessments", "tip:list", "view-profiles"],
            "organisation_lead": ["view-draft-assessments", "tip:list", "view-profiles"],
            "organisation_user": ["view-draft-assessments", "tip:list"],
        }
        for role, url_names in first_pages.items():
            _, profile = self._login_with_role(role, self.test_organisation)
            for url_name in url_names:
                client = Client()
                client.force_login(profile.user)
                self.assertNotIn("current_profile_id", client.session)

                response = client.get(reverse(url_name))

                with self.subTest(role=role, page=url_name):
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(client.session["current_profile_id"], profile.id)
                    self.assertContains(response, f"&middot; {profile.organisation.name}")

    def test_dashboard_is_current_on_the_review_list(self):
        # Dashboard takes assessors and reviewers to the review list.
        for role in ["assessor", "reviewer"]:
            client, _ = self._login_with_role(role, self.test_organisation)

            response = client.get(reverse("review-list"))

            with self.subTest(role=role):
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.current_sections(response), ["Dashboard"])

    def test_one_membership_and_no_session_profile_shows_the_council_and_sections(self):
        # Signed in, but no page has chosen a profile yet: the header chooses it,
        # the same way the Dashboard does, and every section it shows then opens.
        expected = {
            "cyber_advisor": ["Dashboard", "Services and systems", "Assessments", "Improvement plan", "People"],
            "organisation_lead": ["Dashboard", "Assessments", "Improvement plan", "People"],
            "organisation_user": ["Dashboard", "Assessments", "Improvement plan"],
        }
        for role, labels in expected.items():
            _, profile = self._login_with_role(role, self.test_organisation)
            client = Client()
            client.force_login(profile.user)
            self.assertNotIn("current_profile_id", client.session)

            response = client.get(reverse("help"))

            with self.subTest(role=role):
                self.assertContains(response, f"&middot; {profile.organisation.name}")
                self.assertEqual([label for label, _ in self.navigation(response)], labels)
                self.assertEqual(client.session["current_profile_id"], profile.id)
                for label, url in self.navigation(response):
                    self.assertEqual(client.get(url).status_code, 200, label)

    def test_pdfs_leave_out_the_navigation_and_the_person(self):
        # PDFs are rendered from the same templates with pdf_printing set.
        client, profile = self._login_with_role("organisation_lead", self.test_organisation)
        request = client.get(reverse("help")).wsgi_request

        on_screen = render_to_string("help.html", {}, request=request)
        in_pdf = render_to_string("help.html", {"pdf_printing": True}, request=request)

        self.assertIn("webcaf-signed-in-as", on_screen)
        self.assertNotIn("govuk-service-navigation", in_pdf)
        self.assertNotIn("webcaf-signed-in-as", in_pdf)
        self.assertNotIn(profile.user.email, in_pdf)
        self.assertNotIn("Big organisation", in_pdf)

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
        # Load the settings file afresh with neither variable set, so the default is what is tested.
        settings_file = Path(__file__).resolve().parents[1] / "webcaf" / "settings.py"
        environment = {
            k: v
            for k, v in os.environ.items()
            if k not in {"FOOTER_ACCESSIBILITY_STATEMENT_ENABLED", "FOOTER_PRIVACY_NOTICE_ENABLED"}
        }
        # A developer's webcaf/.env must not decide the result, so it is not read.
        with patch.dict(os.environ, environment, clear=True), patch("environ.Env.read_env"):
            loaded = runpy.run_path(str(settings_file))

        self.assertIs(loaded["FOOTER_ACCESSIBILITY_STATEMENT_ENABLED"], False)
        self.assertIs(loaded["FOOTER_PRIVACY_NOTICE_ENABLED"], False)

    def test_footer_has_the_crown_licence_and_copyright(self):
        footer = self.footer_of(self.client.get(reverse("index")))

        self.assertIn("govuk-footer__crown", footer)
        self.assertIn("Open Government Licence v3.0", footer)
        self.assertIn("© Crown copyright", footer)
        self.assertIn('href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"', footer)
        self.assertIn(
            'href="https://www.nationalarchives.gov.uk/information-management/re-using-public-sector-information/'
            'uk-government-licensing-framework/crown-copyright/"',
            footer,
        )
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


TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "webcaf" / "webcaf" / "templates"
LAYOUT_PARTIALS = ["layout/header.html", "layout/service_navigation.html", "layout/footer.html"]


class SharedLayoutTest(BaseViewTest):
    """The header, navigation and footer exist once, in layout/, and every page uses them."""

    def test_header_navigation_and_footer_markup_lives_only_in_the_layout_partials(self):
        markup = re.compile(r'class="govuk-(header|service-navigation|footer)[" ]')
        for template in TEMPLATES_DIR.rglob("*.html"):
            name = template.relative_to(TEMPLATES_DIR).as_posix()
            if name.startswith(("layout/", "admin/")):
                continue
            with self.subTest(template=name):
                self.assertIsNone(markup.search(template.read_text()), "copies the shared layout markup")

    def test_no_page_replaces_the_shared_header_or_footer(self):
        block = re.compile(r"{%\s*block\s+(header|footer)\s*%}")
        for template in TEMPLATES_DIR.rglob("*.html"):
            name = template.relative_to(TEMPLATES_DIR).as_posix()
            if name == "base.html" or name.startswith("admin/"):
                continue
            with self.subTest(template=name):
                self.assertIsNone(block.search(template.read_text()), "overrides the shared header or footer block")

    def test_every_page_title_keeps_the_service_name(self):
        # A page that sets its own title must keep base.html's suffix with {{ block.super }}.
        title_block = re.compile(r"{%\s*block\s+title\s*%}(.*?){%\s*endblock", re.S)
        for template in TEMPLATES_DIR.rglob("*.html"):
            name = template.relative_to(TEMPLATES_DIR).as_posix()
            if name == "base.html" or name.startswith("admin/"):
                continue
            for body in title_block.findall(template.read_text()):
                with self.subTest(template=name):
                    self.assertIn("block.super", body, "replaces the title without the service name")

    def test_each_kind_of_page_renders_the_shared_partials_once(self):
        lead, _ = self._login_with_role("organisation_lead", self.test_organisation)
        assessor, _ = self._login_with_role("assessor", self.test_organisation)
        pages = [
            ("start page, signed out", self.client, reverse("index")),
            ("help, signed out", self.client, reverse("help")),
            ("dashboard", lead, reverse("my-account")),
            ("people", lead, reverse("view-profiles")),
            ("improvement plan", lead, reverse("tip:list")),
            ("review list", assessor, reverse("review-list")),
            ("not found", lead, "/no-such-page/"),
        ]
        for label, client, url in pages:
            with self.subTest(page=label):
                response = client.get(url)
                html = response.content.decode()
                used = [template.name for template in response.templates]

                for partial in LAYOUT_PARTIALS:
                    self.assertIn(partial, used)
                self.assertEqual(html.count('<header class="govuk-header"'), 1)
                self.assertEqual(html.count('class="govuk-service-navigation"'), 1)
                self.assertEqual(html.count('<footer class="govuk-footer"'), 1)
