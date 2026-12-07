import re
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

GUIDANCE_URL = (
    "https://www.security.gov.uk/policy-and-guidance/cyber-assessment-framework-caf-for-local-government/prepare/"
)

FUNCTIONS = [
    "record your essential services and the critical systems they depend on",
    "decide what to assess this year",
    "work with colleagues to complete your self-assessments",
    "securely share your self-assessments and evidence with an independent assurer",
    "create and manage your improvement and implementation plan (IIP)",
]


class StartPageTest(TestCase):
    def get_main(self, response=None):
        response = response or self.client.get(reverse("index"))
        html = response.content.decode()
        return html[html.index("<main") : html.index("</main>")]

    def test_public_page_opens_without_signing_in(self):
        response = self.client.get(reverse("index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            '<h1 class="govuk-heading-xl">Assess and manage your council\'s cyber resilience</h1>',
            html=True,
        )
        self.assertContains(
            response,
            '<p class="govuk-body">Use this service to complete the Cyber Assessment Framework (CAF) for local '
            "government.</p>",
            html=True,
        )

    def test_public_page_lists_the_five_service_functions_in_order(self):
        main = self.get_main()

        bullets = re.findall(r"<li>(.*?)</li>", main)
        self.assertEqual(bullets, FUNCTIONS)
        self.assertIn('<p class="govuk-body">You can:</p>', main)

    def test_public_page_is_the_same_when_signed_in(self):
        signed_out = self.get_main()
        self.client.force_login(User.objects.create_user("jo", "jo@example.gov.uk"))

        self.assertEqual(self.get_main(), signed_out)

    def test_sign_in_guidance_and_the_non_council_email_inset(self):
        response = self.client.get(reverse("index"))

        self.assertContains(
            response,
            '<p class="govuk-body">On the next page you can sign in with your council email address.</p>',
            html=True,
        )
        self.assertContains(
            response,
            '<div class="govuk-inset-text">If you need to use a non-council email address, contact the CAF team at '
            "caf@localdigital.gov.uk to request access.</div>",
            html=True,
        )

    def test_start_now_is_a_start_button_to_the_signed_in_service(self):
        main = self.get_main()

        button = re.search(r"<a [^>]*govuk-button--start[^>]*>(.*?)</a>", main, re.S)
        self.assertIsNotNone(button)
        self.assertIn(f'href="{reverse("my-account")}"', button.group(0))
        self.assertIn('role="button"', button.group(0))
        self.assertEqual(re.sub(r"<svg.*</svg>", "", button.group(1), flags=re.S).strip(), "Start now")
        self.assertNotIn("Sign in", main)

    @override_settings(LOGIN_URL="oidc_authentication_init")
    def test_start_now_begins_the_internal_access_sign_in_when_signed_out(self):
        response = self.client.get(reverse("my-account"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.url).path, reverse("oidc_authentication_init"))

    def test_before_you_start_has_one_line_and_the_guidance_link(self):
        main = self.get_main()

        section = main[main.index("Before you start") :]
        paragraphs = re.findall(r"<p[^>]*>\s*(.*?)\s*</p>", section, re.S)
        self.assertEqual(len(paragraphs), 2)
        self.assertEqual(paragraphs[0], "You will need your council email address to sign in.")
        self.assertIn("Read how to prepare for the CAF (opens in new tab)</a>", paragraphs[1])
        self.assertNotRegex(section, r"<(ul|ol|h2|h3|div)\b")
        self.assertContains(
            self.client.get(reverse("index")),
            f'<a class="govuk-link" href="{GUIDANCE_URL}" target="_blank" rel="noreferrer noopener">'
            "Read how to prepare for the CAF (opens in new tab)</a>",
            html=True,
        )

    def test_content_follows_the_design_order(self):
        main = self.get_main()

        order = [
            "Assess and manage your council",
            "Use this service to complete",
            "You can:",
            FUNCTIONS[0],
            FUNCTIONS[-1],
            "On the next page you can sign in",
            "govuk-inset-text",
            "Start now",
            "Before you start",
            "You will need your council email address to sign in.",
            "Read how to prepare for the CAF (opens in new tab)",
        ]
        positions = [main.index(text) for text in order]
        self.assertEqual(positions, sorted(positions))

    def test_old_govassure_content_is_gone(self):
        main = self.get_main()

        for old in ("Access WebCAF", "GovAssure", "If you are a reviewer", "Session timeout warning", "stage 3"):
            self.assertNotIn(old, main)
