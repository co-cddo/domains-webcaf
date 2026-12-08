from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase

from webcaf.context_processors import variable_page_content


class GoogleAnalyticsContextProcessorTest(SimpleTestCase):
    def test_context_controls_notice_on_any_page_except_cookies(self):
        for analytics_id in ["G-XXXXXXXXXX", "GTM-TEST", "", "invalid"]:
            for route in ["index", "help", "my-account", "cookies"]:
                with self.subTest(analytics_id=analytics_id, route=route):
                    request = SimpleNamespace(COOKIES={}, resolver_match=SimpleNamespace(view_name=route))
                    with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": analytics_id}):
                        context = variable_page_content(request)
                    self.assertEqual(
                        context["show_cookie_banner"],
                        analytics_id in ["G-XXXXXXXXXX", "GTM-TEST"] and route != "cookies",
                    )

    def test_requestless_rendering_does_not_offer_cookie_controls(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "G-XXXXXXXXXX"}):
            self.assertFalse(variable_page_content(None)["show_cookie_banner"])

    def test_ga4_measurement_id_is_exposed_to_templates(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "G-XXXXXXXXXX"}):
            context = variable_page_content(None)

        self.assertEqual(context["GOOGLE_ANALYTICS_ID"], "G-XXXXXXXXXX")
        self.assertEqual(context["GOOGLE_ANALYTICS_TYPE"], "ga4")

    def test_gtm_container_id_remains_supported(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "GTM-TEST"}):
            context = variable_page_content(None)

        self.assertEqual(context["GOOGLE_ANALYTICS_ID"], "GTM-TEST")
        self.assertEqual(context["GOOGLE_ANALYTICS_TYPE"], "gtm")

    def test_invalid_id_disables_analytics(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "not-a-google-id"}):
            context = variable_page_content(None)

        self.assertEqual(context["GOOGLE_ANALYTICS_ID"], "")
        self.assertEqual(context["GOOGLE_ANALYTICS_TYPE"], "")

    def test_named_route_is_used_as_safe_analytics_page_id(self):
        request = SimpleNamespace(resolver_match=SimpleNamespace(view_name="edit-system"))

        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "G-XXXXXXXXXX"}):
            context = variable_page_content(request)

        self.assertEqual(context["GOOGLE_ANALYTICS_PAGE_ID"], "edit-system")

    def test_unmapped_request_uses_non_personal_fallback_page_id(self):
        with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "G-XXXXXXXXXX"}):
            context = variable_page_content(None)

        self.assertEqual(context["GOOGLE_ANALYTICS_PAGE_ID"], "unmapped-page")


class GoogleAnalyticsTemplateTest(SimpleTestCase):
    def test_gtm_noscript_requires_explicit_valid_consent(self):
        for cookies, allowed in [
            ({}, False),
            ({"cookies_accepted": "true"}, False),
            ({"cookies_preference_set": "true", "cookies_accepted": "invalid"}, False),
            ({"cookies_preference_set": "true", "cookies_accepted": "false"}, False),
            ({"cookies_preference_set": "true", "cookies_accepted": "true"}, True),
        ]:
            with self.subTest(cookies=cookies):
                request = RequestFactory().get("/")
                request.COOKIES = cookies
                request.user = AnonymousUser()
                request.csp_nonce = "test-nonce"
                with patch.dict("os.environ", {"GOOGLE_ANALYTICS_ID": "GTM-TEST"}):
                    html = render_to_string("base.html", request=request)

                self.assertEqual("googletagmanager.com/ns.html" in html, allowed)

    def test_ga4_tag_is_inert_until_cookie_consent(self):
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        request.csp_nonce = "test-nonce"

        html = render_to_string(
            "base.html",
            {
                "GOOGLE_ANALYTICS_ID": "G-XXXXXXXXXX",
                "GOOGLE_ANALYTICS_TYPE": "ga4",
                "GOOGLE_ANALYTICS_PAGE_ID": "edit-system",
            },
            request=request,
        )

        self.assertIn('type="unknown/type" id="google-analytics-script" data-analytics-script', html)
        self.assertIn('data-ga4-measurement-id="G-XXXXXXXXXX"', html)
        self.assertIn("https://www.googletagmanager.com/gtag/js?id=", html)
        self.assertIn("'cookie_domain':'none'", html)
        self.assertIn(
            "'page_title':'Complete a WebCAF self-assessment'",
            html,
        )
        self.assertIn("'page_location':b+encodeURIComponent(p)", html)
        self.assertIn("'page_referrer':b+encodeURIComponent(r)", html)
        self.assertIn("'G-XXXXXXXXXX','edit\\u002Dsystem'", html)
        self.assertNotIn("document.title", html)
        self.assertNotIn("d.referrer", html)
        self.assertNotIn("w.location.href", html)
        self.assertNotIn("googletagmanager.com/ns.html", html)

    def test_analytics_markup_is_omitted_without_configuration(self):
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        request.csp_nonce = "test-nonce"

        html = render_to_string(
            "base.html",
            {"GOOGLE_ANALYTICS_ID": "", "GOOGLE_ANALYTICS_TYPE": ""},
            request=request,
        )

        self.assertNotIn("data-analytics-script", html)
        self.assertNotIn("cookie-banner-done", html)
