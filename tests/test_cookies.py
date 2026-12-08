from unittest.mock import patch
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.template.loader import render_to_string
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from tests.test_views.base_view_test import BaseViewTest
from webcaf.webcaf.utils.cookies import get_analytics_preference


class AnalyticsPreferenceTest(SimpleTestCase):
    def test_only_complete_explicit_preferences_are_valid(self):
        cases = [
            ({}, None),
            ({"cookies_accepted": "true"}, None),
            ({"cookies_preference_set": "true"}, None),
            ({"cookies_preference_set": "false", "cookies_accepted": "true"}, None),
            ({"cookies_preference_set": "garbage", "cookies_accepted": "true"}, None),
            ({"cookies_preference_set": "true", "cookies_accepted": "garbage"}, None),
            ({"cookies_preference_set": "true", "cookies_accepted": "true"}, "true"),
            ({"cookies_preference_set": "true", "cookies_accepted": "false"}, "false"),
        ]
        for cookies, expected in cases:
            with self.subTest(cookies=cookies):
                self.assertEqual(get_analytics_preference(cookies), expected)


class CookieSettingsTest(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "G-XXXXXXXXXX"}))
        self.start_url = reverse("index")
        self.cookies_url = reverse("cookies")

    def save_preference(self, preference, **kwargs):
        return self.client.post(self.cookies_url, {"analytics": preference}, **kwargs)

    def assert_selected(self, response, preference):
        self.assertEqual(response.context["form"]["analytics"].value(), preference)
        for value, suffix in [("true", ""), ("false", "_1")]:
            checked = " checked" if value == preference else ""
            self.assertContains(
                response,
                f'<input type="radio" name="analytics" id="id_analytics{suffix}" '
                f'value="{value}" class="govuk-radios__input"{checked}>',
                html=True,
            )

    def test_first_visit_has_notice_between_header_and_phase_banner(self):
        response = self.client.get(self.start_url)

        self.assertContains(response, "Cookies on Assess and manage your council’s cyber resilience")
        self.assertContains(response, "Accept analytics cookies")
        self.assertContains(response, "Reject analytics cookies")
        query = urlencode({"return_to": self.start_url})
        self.assertContains(response, f'href="{self.cookies_url}?{query}">View cookies</a>')
        self.assertContains(response, f'<form method="post" action="{self.cookies_url}" data-cookie-preference-form>')
        html = response.content.decode()
        self.assertLess(html.index("</header>"), html.index('id="cookie-banner"'))
        self.assertLess(html.index("govuk-service-navigation"), html.index('id="cookie-banner"'))
        self.assertLess(html.index('id="cookie-banner"'), html.index("govuk-phase-banner"))
        self.assertNotContains(response, "cookie-banner-done")
        self.assertNotContains(response, 'href="/cookies"')
        self.assertNotIn("cookies_accepted", response.cookies)
        self.assertNotIn("cookies_preference_set", response.cookies)

    def test_notice_appears_on_each_public_entry_page_until_a_choice_is_saved(self):
        for route in ["index", "help", "privacy", "accessibility", "assessor-index", "peer-review-index"]:
            with self.subTest(route=route):
                self.assertContains(self.client.get(reverse(route)), 'id="cookie-banner"')

    def test_notice_is_hidden_on_settings_get_invalid_post_and_success(self):
        for response in [
            self.client.get(self.cookies_url),
            self.client.post(self.cookies_url, {}),
            self.save_preference("false", follow=True),
        ]:
            self.assertNotContains(response, 'id="cookie-banner"')

    def test_no_notice_without_optional_analytics_but_settings_remain_available(self):
        for analytics_id in ["", "invalid-id"]:
            with self.subTest(analytics_id=analytics_id):
                with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": analytics_id}):
                    for route in ["index", "help", "privacy"]:
                        response = self.client.get(reverse(route))
                        self.assertNotContains(response, 'id="cookie-banner"')
                        self.assertNotContains(response, "data-analytics-script")
                        self.assertContains(response, f'href="{self.cookies_url}"')
                    response = self.client.get(self.cookies_url)
                    self.assertContains(response, "Save cookie settings")
                    self.assertNotContains(response, 'id="cookie-banner"')

    def test_banner_is_not_rendered_in_pdfs(self):
        request = RequestFactory().get(reverse("help"))
        request.user = AnonymousUser()
        html = render_to_string("base.html", {"pdf_printing": True}, request=request)
        self.assertNotIn('id="cookie-banner"', html)

    def test_banner_actions_preserve_the_origin_without_requiring_a_referrer(self):
        origin = reverse("help") + "?section=contact&from=bookmark"
        response = self.client.get(origin)
        self.assertContains(response, f'<input type="hidden" name="return_to" value="{origin}">', html=True)
        query = urlencode({"return_to": origin})
        self.assertContains(
            response,
            f'<a class="govuk-link" href="{self.cookies_url}?{query}">View cookies</a>',
            html=True,
        )
        response = self.client.get(self.cookies_url, {"return_to": origin})
        self.assertEqual(response.context["cookie_return_url"], origin)
        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                response = self.client.post(
                    self.cookies_url, {"analytics": preference, "return_to": origin}, follow=True
                )
                self.assertEqual(response.context["cookie_return_url"], origin)
                self.assertContains(
                    response,
                    f'<a id="cookie-success-back-link" class="govuk-link" href="{origin}">'
                    "Go back to the page you were looking at</a>",
                    html=True,
                )
                self.assert_selected(response, preference)
                self.assertNotContains(self.client.get(origin), 'id="cookie-banner"')

    def test_either_saved_preference_hides_notice(self):
        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                self.client.cookies["cookies_preference_set"] = "true"
                self.client.cookies["cookies_accepted"] = preference
                for route in ["index", "help", "privacy", "assessor-index", "peer-review-index"]:
                    self.assertNotContains(self.client.get(reverse(route)), 'id="cookie-banner"')

    def test_incomplete_or_invalid_preferences_do_not_hide_notice_or_select_radio(self):
        for cookies in [
            {"cookies_preference_set": "true"},
            {"cookies_accepted": "true"},
            {"cookies_preference_set": "false", "cookies_accepted": "true"},
            {"cookies_preference_set": "true", "cookies_accepted": "invalid"},
        ]:
            with self.subTest(cookies=cookies):
                self.client.cookies.clear()
                for name, value in cookies.items():
                    self.client.cookies[name] = value
                for route in ["index", "help"]:
                    self.assertContains(self.client.get(reverse(route)), 'id="cookie-banner"')
                self.assert_selected(self.client.get(self.cookies_url), None)

    def test_ordinary_settings_visit_has_required_content_no_selection_and_no_confirmation(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": ""}):
            response = self.client.get(self.cookies_url)

        self.assertContains(response, '<h1 class="govuk-heading-l">Cookies</h1>', html=True)
        for text in [
            "Cookies are small files saved on your phone, tablet or computer",
            "Essential cookies",
            "We do not",
            "need to ask permission to use them.",
            "We remember your cookie choice for up to 24 months.",
            "You can still use the whole service.",
            "Analytics cookies (optional)",
            "With your permission, we use Google Analytics",
            "Use cookies that measure my website use",
            "Do not use cookies that measure my website use",
            "Save cookie settings",
        ]:
            self.assertContains(response, text)
        self.assert_selected(response, None)
        self.assertNotContains(response, 'id="success-banner"')
        self.assertNotContains(response, "Types of essential cookies")
        self.assertNotContains(response, "Government services and external websites")

    def test_accept_and_reject_redirect_to_settings_with_identical_confirmation(self):
        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                response = self.save_preference(preference, follow=True)

                self.assertEqual(response.redirect_chain, [(self.cookies_url, 302)])
                self.assertContains(response, "Your cookie settings were saved")
                self.assertContains(response, "Government services may set additional cookies and, if so, will have")
                self.assertContains(response, "their own cookie policy and banner.")
                self.assertContains(
                    response,
                    f'<a id="cookie-success-back-link" class="govuk-link" href="{self.start_url}">'
                    "Go back to the page you were looking at</a>",
                    html=True,
                )
                self.assertNotContains(response, 'id="cookie-banner"')
                self.assertNotContains(response, "You have accepted additional cookies")
                html = response.content.decode()
                self.assertLess(html.index('id="success-banner"'), html.index('<h1 class="govuk-heading-l">Cookies'))
                self.assert_selected(response, preference)
                self.assertEqual(self.client.cookies["cookies_preference_set"].value, "true")
                self.assertEqual(self.client.cookies["cookies_accepted"].value, preference)

    def test_settings_captures_same_host_referrer_as_an_internal_return_path(self):
        destination = reverse("help") + "?section=contact&from=footer#support"
        response = self.client.get(self.cookies_url, HTTP_REFERER=f"http://testserver{destination}")

        self.assertEqual(response.context["cookie_return_url"], destination)
        self.assertContains(response, f'<input type="hidden" name="return_to" value="{destination}">', html=True)
        self.assertNotContains(response, 'id="cookie-success-back-link"')

    def test_return_path_survives_validation_redirect_refresh_and_repeated_saves(self):
        destination = reverse("help") + "?section=contact&from=footer#support"
        response = self.client.post(self.cookies_url, {"return_to": destination})
        self.assertContains(response, "There is a problem")
        self.assertEqual(response.context["cookie_return_url"], destination)

        success_url = f"{self.cookies_url}?{urlencode({'return_to': destination})}"
        for preference in ["true", "false", "false"]:
            with self.subTest(preference=preference):
                response = self.client.post(
                    self.cookies_url,
                    {"analytics": preference, "return_to": response.context["cookie_return_url"]},
                    HTTP_REFERER=f"http://testserver{self.cookies_url}",
                    follow=True,
                )

                self.assertEqual(response.redirect_chain, [(success_url, 302)])
                self.assertEqual(response.context["cookie_return_url"], destination)
                self.assertContains(
                    response,
                    f'<a id="cookie-success-back-link" class="govuk-link" href="{destination}">'
                    "Go back to the page you were looking at</a>",
                    html=True,
                )
                self.assert_selected(response, preference)
                response = self.client.get(success_url, HTTP_REFERER=f"http://testserver{success_url}")
                self.assertEqual(response.context["cookie_return_url"], destination)
                self.assertNotContains(response, 'id="success-banner"')

    def test_return_urls_are_validated_from_referrer_query_and_post(self):
        unsafe_destinations = [
            "",
            "https://external.example/path",
            "//external.example/path",
            "///external.example/path",
            "////external.example/path",
            "/\\external.example/path",
            "http://testserver//external.example/path",
            "https://testserver//external.example/path",
            "https://testserver///external.example/path",
            "https://testserver//external.example/path?section=contact#support",
            r"https://testserver/\external.example/path",
            r"https://testserver/\\external.example/path",
            "https://testserver.external.example/path",
            "http://testserver@external.example/path",
            "javascript:alert(1)",
            "https://[malformed/path",
            "relative/path",
            self.cookies_url,
            self.cookies_url.rstrip("/"),
            f"http://testserver{self.cookies_url}?return_to=/public/help/",
        ]
        for destination in unsafe_destinations:
            with self.subTest(destination=destination):
                response = self.client.get(self.cookies_url, HTTP_REFERER=destination)
                self.assertEqual(response.context["cookie_return_url"], self.start_url)
                response = self.client.get(self.cookies_url, {"return_to": destination})
                self.assertEqual(response.context["cookie_return_url"], self.start_url)
                response = self.client.post(
                    self.cookies_url, {"analytics": "false", "return_to": destination}, follow=True
                )
                self.assertEqual(response.redirect_chain, [(self.cookies_url, 302)])
                self.assertEqual(response.context["cookie_return_url"], self.start_url)

    def test_pending_confirmation_cannot_render_an_external_normalized_return_link(self):
        for destination in [
            "https://testserver//external.example/path",
            r"https://testserver/\external.example/path",
        ]:
            with self.subTest(destination=destination):
                # Leave the flash message pending, then open a crafted settings URL.
                self.save_preference("false")
                response = self.client.get(self.cookies_url, {"return_to": destination})

                self.assertContains(response, 'id="success-banner"')
                self.assertContains(
                    response,
                    f'<a id="cookie-success-back-link" class="govuk-link" href="{self.start_url}">'
                    "Go back to the page you were looking at</a>",
                    html=True,
                )

    def test_same_host_absolute_return_url_is_normalized_before_rendering(self):
        response = self.client.post(
            self.cookies_url,
            {"analytics": "true", "return_to": f"http://testserver{reverse('help')}"},
            follow=True,
        )

        self.assertEqual(response.context["cookie_return_url"], reverse("help"))
        self.assertContains(response, 'id="cookie-success-back-link"')

    def test_secure_requests_reject_insecure_absolute_return_urls(self):
        response = self.client.post(
            self.cookies_url,
            {"analytics": "false", "return_to": f"http://testserver{reverse('help')}"},
            secure=True,
            follow=True,
        )

        self.assertEqual(response.context["cookie_return_url"], self.start_url)

    def test_confirmation_is_not_repeated_on_refresh_or_ordinary_return(self):
        self.save_preference("true")
        self.assertContains(self.client.get(self.cookies_url), 'id="success-banner"')
        self.assertNotContains(self.client.get(self.cookies_url), 'id="success-banner"')
        self.client.get(self.start_url)
        self.assertNotContains(self.client.get(self.cookies_url), 'id="success-banner"')

    def test_query_parameters_cannot_save_preference_or_show_confirmation(self):
        response = self.client.get(self.cookies_url, {"analytics": "true", "saved": "true"})

        self.assertNotContains(response, 'id="success-banner"')
        self.assertNotIn("cookies_accepted", response.cookies)
        self.assert_selected(response, None)

    def test_change_both_directions_and_save_same_choice_again(self):
        for preference in ["true", "false", "false", "true", "true"]:
            with self.subTest(preference=preference):
                response = self.save_preference(preference, follow=True)

                self.assertContains(response, 'id="success-banner"')
                self.assert_selected(response, preference)
                self.assert_selected(self.client.get(self.cookies_url), preference)

    def test_missing_or_invalid_choice_shows_error_without_saving(self):
        for data in [{}, {"analytics": ""}, {"analytics": "invalid"}]:
            with self.subTest(data=data):
                response = self.client.post(self.cookies_url, data)

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "There is a problem")
                self.assertContains(response, "Select whether to use analytics cookies")
                self.assertContains(response, 'href="#id_analytics"')
                self.assertContains(response, 'aria-describedby="analytics-description id_analytics_error"')
                self.assertNotContains(response, 'id="success-banner"')
                self.assertNotIn("cookies_accepted", response.cookies)
                self.assertNotIn("cookies_preference_set", response.cookies)

    def test_invalid_submission_does_not_overwrite_existing_preference(self):
        self.save_preference("true", follow=True)

        response = self.save_preference("invalid")

        self.assertNotContains(response, 'id="success-banner"')
        self.assertEqual(self.client.cookies["cookies_accepted"].value, "true")
        self.assert_selected(self.client.get(self.cookies_url), "true")

    def test_preferences_are_persistent_host_only_root_cookies(self):
        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                response = self.save_preference(preference, secure=True)

                for name in ["cookies_preference_set", "cookies_accepted"]:
                    cookie = response.cookies[name]
                    self.assertEqual(cookie["max-age"], 60 * 60 * 24 * 730)
                    self.assertTrue(cookie["expires"])
                    self.assertTrue(cookie["secure"])
                    self.assertEqual(cookie["path"], "/")
                    self.assertEqual(cookie["domain"], "")
                    self.assertEqual(cookie["samesite"], "Lax")
                    # The existing analytics JavaScript needs to read the consent cookies.
                    self.assertFalse(cookie["httponly"])

    @override_settings(COOKIE_PREFERENCE_MAX_AGE=1234, SESSION_COOKIE_SECURE=False)
    def test_cookie_lifetime_is_configurable_and_local_http_is_supported(self):
        response = self.save_preference("false")

        self.assertEqual(response.cookies["cookies_accepted"]["max-age"], 1234)
        self.assertFalse(response.cookies["cookies_accepted"]["secure"])

    def test_rejection_expires_only_the_configured_ga4_cookies(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": " g-abcdefghij "}):
            response = self.save_preference("false", secure=True)

        self.assertEqual({name for name in response.cookies if name.startswith("_ga")}, {"_ga", "_ga_ABCDEFGHIJ"})
        for name in ["_ga", "_ga_ABCDEFGHIJ"]:
            cookie = response.cookies[name]
            self.assertEqual(cookie["max-age"], 0)
            self.assertEqual(cookie["path"], "/")
            self.assertEqual(cookie["domain"], "")
        self.assertEqual(response.cookies["cookies_accepted"].value, "false")

    def test_acceptance_and_invalid_posts_do_not_expire_ga4_cookies(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "G-ABCDEFGHIJ"}):
            for preference in ["true", "invalid"]:
                with self.subTest(preference=preference):
                    response = self.save_preference(preference)
                    self.assertNotIn("_ga", response.cookies)
                    self.assertNotIn("_ga_ABCDEFGHIJ", response.cookies)

    def test_rejection_does_not_expire_ga4_cookies_without_a_ga4_configuration(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "GTM-TEST"}):
            response = self.save_preference("false")

        self.assertNotIn("_ga", response.cookies)

    @override_settings(SESSION_COOKIE_SECURE=True)
    def test_secure_cookie_policy_cannot_be_downgraded_by_request_scheme(self):
        response = self.save_preference("false")

        self.assertTrue(response.cookies["cookies_accepted"]["secure"])

    def test_choice_survives_new_session_with_only_persistent_preference_cookies(self):
        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                response = self.save_preference(preference)
                new_client = Client()
                for name in ["cookies_preference_set", "cookies_accepted"]:
                    new_client.cookies[name] = response.cookies[name].value

                self.assertNotContains(new_client.get(self.start_url), 'id="cookie-banner"')
                self.assert_selected(new_client.get(self.cookies_url), preference)

    def test_preference_remains_editable_when_signed_in(self):
        user = User.objects.create_user(username="cookie-test")
        self.client.force_login(user)

        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                response = self.save_preference(preference, follow=True)
                self.assertContains(response, 'id="success-banner"')
                self.assert_selected(response, preference)

    def test_saving_either_choice_preserves_essential_session_and_csrf_cookies(self):
        session = self.client.session
        session["preserved"] = "essential session data"
        session.save()
        self.client.get(self.cookies_url)
        csrf_cookie = self.client.cookies[settings.CSRF_COOKIE_NAME].value

        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                self.save_preference(preference, follow=True)

                self.assertEqual(self.client.session["preserved"], "essential session data")
                self.assertEqual(self.client.cookies[settings.CSRF_COOKIE_NAME].value, csrf_cookie)

    def test_forms_require_csrf_and_accept_valid_csrf_without_javascript(self):
        client = Client(enforce_csrf_checks=True)
        client.get(self.start_url)

        response = client.post(self.cookies_url, {"analytics": "true"})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("cookies_accepted", response.cookies)

        for preference in ["true", "false"]:
            with self.subTest(preference=preference):
                response = client.post(
                    self.cookies_url,
                    {
                        "analytics": preference,
                        "csrfmiddlewaretoken": client.cookies[settings.CSRF_COOKIE_NAME].value,
                    },
                    follow=True,
                )
                self.assertContains(response, 'id="success-banner"')
                self.assert_selected(response, preference)


class SignedInCookieNoticeTest(BaseViewTest):
    def test_bookmarked_signed_in_pages_show_notice_until_a_preference_is_saved(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "GTM-TEST"}):
            for preference in ["true", "false"]:
                client, _ = self._login_with_role("organisation_lead", self.test_organisation)
                for route in ["my-account", "view-draft-assessments", "view-profiles"]:
                    with self.subTest(route=route, preference=preference):
                        self.assertContains(client.get(reverse(route)), 'id="cookie-banner"')
                client.post(reverse("cookies"), {"analytics": preference}, follow=True)
                for route in ["my-account", "view-draft-assessments", "view-profiles"]:
                    with self.subTest(route=route, preference=preference):
                        self.assertNotContains(client.get(reverse(route)), 'id="cookie-banner"')
