"""
Tests for LoginRequiredMiddleware.

This module tests the authentication middleware that enforces login requirements
for non-exempt URLs and handles 2FA verification.
"""

from unittest.mock import Mock, patch

from django.http import HttpRequest, HttpResponse
from django.test import TestCase, override_settings
from django.urls import Resolver404, reverse

from webcaf.auth import LoginRequiredMiddleware


def make_user(*, authenticated=True, verified=True, staff=False, user_id=1):
    class UserStub:
        is_authenticated = authenticated
        is_anonymous = not authenticated
        is_staff = staff
        id = user_id

        def is_verified(self):
            return verified

    return UserStub()


@override_settings(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}})
class LoginRequiredMiddlewareTest(TestCase):
    """Test suite for LoginRequiredMiddleware."""

    def setUp(self):
        """Set up test fixtures."""
        self.get_response = Mock(return_value=HttpResponse("OK"))
        self.middleware = LoginRequiredMiddleware(self.get_response)
        self.request = HttpRequest()
        self.user = make_user(authenticated=True, verified=True, staff=False, user_id=42)

    def test_middleware_initialization(self):
        """Test that middleware initializes with correct exempt URLs."""
        self.assertIn(reverse("one_login:login"), self.middleware.exempt_url_prefixes)
        self.assertIn(reverse("one_login:callback"), self.middleware.exempt_url_prefixes)
        self.assertIn("/assets/", self.middleware.exempt_url_prefixes)
        self.assertIn("/static/", self.middleware.exempt_url_prefixes)
        self.assertIn("/media", self.middleware.exempt_url_prefixes)
        self.assertIn("/public/", self.middleware.exempt_url_prefixes)
        self.assertIn("/session-expired/", self.middleware.exempt_url_prefixes)
        self.assertIn("/logout/", self.middleware.exempt_url_prefixes)
        self.assertIn("/", self.middleware.exempt_exact_urls)

    def test_exempt_url_prefix_allows_access(self):
        """Test that URLs with exempt prefixes allow access without authentication."""
        exempt_paths = [
            "/admin/login/",
            "/assets/css/style.css",
            "/static/js/app.js",
            "/media/image.png",
            "/public/page",
            "/session-expired/",
            "/logout/",
        ]

        for path in exempt_paths:
            self.request.path = self.request.path_info = path
            self.request.user = make_user(authenticated=False)
            response = self.middleware(self.request)
            self.assertEqual(response.status_code, 200)
            self.get_response.assert_called_with(self.request)

    def test_exempt_exact_url_allows_access(self):
        """Test that exact exempt URLs allow access without authentication."""
        self.request.path = self.request.path_info = "/"
        self.request.user = make_user(authenticated=False)
        response = self.middleware(self.request)
        self.assertEqual(response.status_code, 200)
        self.get_response.assert_called_with(self.request)

    def test_one_login_urls_allow_access(self):
        """Test that One Login URLs allow access without authentication."""
        one_login_paths = [
            reverse("one_login:login"),
            reverse("one_login:callback"),
        ]

        for path in one_login_paths:
            self.request.path = self.request.path_info = path
            self.request.user = make_user(authenticated=False)
            response = self.middleware(self.request)
            self.assertEqual(response.status_code, 200)
            self.get_response.assert_called_with(self.request)

    def test_unauthenticated_user_redirected_to_one_login(self):
        """Test that unauthenticated users are redirected to One Login."""
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = make_user(authenticated=False)
        response = self.middleware(self.request)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("one_login:login"))

    @override_settings(SSO_MODE="dex", LOGIN_URL="oidc_authentication_init")
    def test_unauthenticated_user_redirected_to_oidc(self):
        middleware = LoginRequiredMiddleware(self.get_response)
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = make_user(authenticated=False)

        response = middleware(self.request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("oidc_authentication_init"))
        self.assertIn(reverse("oidc_authentication_callback"), middleware.exempt_url_prefixes)
        self.assertNotIn(reverse("one_login:login"), middleware.exempt_url_prefixes)

    @override_settings(ENABLED_2FA=False)
    def test_authenticated_user_allowed_when_2fa_disabled(self):
        """Test that authenticated users are allowed access when 2FA is disabled."""
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = self.user
        response = self.middleware(self.request)
        self.assertEqual(response.status_code, 200)
        self.get_response.assert_called_with(self.request)

    @override_settings(ENABLED_2FA=True)
    def test_authenticated_unverified_user_redirected_to_verification(self):
        """Test that unverified non-staff users are redirected to 2FA verification page."""
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = self.user
        self.request.user.is_verified = Mock(return_value=False)
        self.request.user.is_staff = False

        response = self.middleware(self.request)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("verify-2fa-token"))

    @override_settings(ENABLED_2FA=True)
    def test_unverified_user_allowed_access_to_verification_page(self):
        """Test that unverified users can access the verification page."""
        self.request.path = self.request.path_info = reverse("verify-2fa-token")
        self.request.user = self.user
        self.request.user.is_verified = Mock(return_value=False)

        response = self.middleware(self.request)
        self.assertEqual(response.status_code, 200)
        self.get_response.assert_called_with(self.request)

    @override_settings(ENABLED_2FA=True)
    def test_unverified_staff_user_is_allowed_when_admin_verification_disabled(self):
        """Unverified staff users bypass 2FA when admin_verification_enabled is False."""
        from webcaf.webcaf.models import Settings

        Settings.objects.update_or_create(pk=1, defaults={"admin_verification_enabled": False})

        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = self.user
        self.request.user.is_verified = Mock(return_value=False)
        self.request.user.is_staff = True

        response = self.middleware(self.request)
        self.assertEqual(response.status_code, 200)
        self.get_response.assert_called_with(self.request)

    @override_settings(ENABLED_2FA=True)
    def test_unverified_staff_user_redirected_when_admin_verification_enabled(self):
        """Unverified staff users are redirected to 2FA when admin_verification_enabled is True."""
        from webcaf.webcaf.models import Settings

        Settings.objects.update_or_create(pk=1, defaults={"admin_verification_enabled": True})

        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = self.user
        self.request.user.is_verified = Mock(return_value=False)
        self.request.user.is_staff = True

        response = self.middleware(self.request)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("verify-2fa-token"))

    def test_multiple_non_exempt_paths_redirect_unauthenticated(self):
        """Test multiple non-exempt paths redirect unauthenticated users."""
        non_exempt_paths = [
            reverse("my-account"),
            reverse("view-profiles"),
            reverse("view-systems"),
            reverse("review-list"),
        ]

        for path in non_exempt_paths:
            self.request.path = self.request.path_info = path
            self.request.user = make_user(authenticated=False)
            response = self.middleware(self.request)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.url, reverse("one_login:login"))

    @patch("webcaf.auth.LoginRequiredMiddleware.logger")
    def test_middleware_logs_force_authentication(self, mock_logger):
        """Test that middleware logs when forcing authentication."""
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = make_user(authenticated=False)
        self.middleware(self.request)
        mock_logger.debug.assert_called_with("Force authentication for %s", reverse("my-account"))

    @patch("webcaf.auth.LoginRequiredMiddleware.logger")
    def test_middleware_logs_allowed_access(self, mock_logger):
        """Test that middleware logs when allowing access to exempt URLs."""
        self.request.path = self.request.path_info = "/static/file.css"
        self.request.user = make_user(authenticated=False)
        self.middleware(self.request)
        mock_logger.debug.assert_called_with(
            "Allowing access to %s, authenticated %s is_staff %s",
            "/static/file.css",
            False,
            False,
        )

    @override_settings(ENABLED_2FA=False)
    @patch("webcaf.auth.LoginRequiredMiddleware.logger")
    def test_middleware_logs_local_dev_access(self, mock_logger):
        """Test that middleware logs when allowing access in local dev mode."""
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = self.user
        self.middleware(self.request)
        mock_logger.debug.assert_called_with("Allowing access for local development or testing")

    def test_unauthenticated_post_to_verify_2fa_redirects_session_expired(self):
        """Unauthenticated POST to verify-2fa-token should redirect to session-expired."""
        self.request.path = self.request.path_info = reverse("verify-2fa-token")
        self.request.method = "POST"
        self.request.user = make_user(authenticated=False)

        response = self.middleware(self.request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("session-expired"))

    def test_unauthenticated_get_to_verify_2fa_redirects_session_expired(self):
        """Unauthenticated GET to verify-2fa-token should redirect to session expired."""
        self.request.path = self.request.path_info = reverse("verify-2fa-token")
        self.request.method = "GET"
        self.request.user = make_user(authenticated=False)

        response = self.middleware(self.request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("session-expired"))

    def test_unauthenticated_admin_paths_pass_through_to_django_admin(self):
        """Unauthenticated requests to /admin/* are passed to Django admin, not redirected to OIDC."""
        admin_paths = ["/admin/", "/admin/users/", "/admin/webcaf/assessment/"]
        for path in admin_paths:
            self.request.path = self.request.path_info = path
            self.request.user = make_user(authenticated=False)
            response = self.middleware(self.request)
            self.assertEqual(response.status_code, 200, f"Expected admin passthrough for {path}")
            self.get_response.assert_called_with(self.request)

    @override_settings(ENABLED_2FA=True)
    def test_authenticated_verified_user_allowed_with_2fa_enabled(self):
        """Authenticated and verified users are allowed through when 2FA is enabled."""
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = make_user(authenticated=True, verified=True, staff=False)

        response = self.middleware(self.request)

        self.assertEqual(response.status_code, 200)
        self.get_response.assert_called_with(self.request)

    def test_unknown_paths_pass_through_without_authentication_or_2fa(self):
        for authenticated in [False, True]:
            with self.subTest(authenticated=authenticated):
                self.request.path = self.request.path_info = "/no-such-page/"
                self.request.user = make_user(authenticated=authenticated, verified=False)

                response = self.middleware(self.request)

                self.assertIs(response, self.get_response.return_value)
                self.get_response.assert_called_with(self.request)

    @patch("webcaf.auth.resolve", side_effect=ValueError("Unexpected resolver failure"))
    def test_unexpected_resolver_errors_are_not_suppressed(self, mock_resolve):
        self.request.path = self.request.path_info = reverse("my-account")
        self.request.user = make_user(authenticated=False)

        with self.assertRaisesMessage(ValueError, "Unexpected resolver failure"):
            self.middleware(self.request)

    @patch("webcaf.auth.resolve", side_effect=Resolver404)
    def test_resolution_uses_path_info_and_request_urlconf(self, mock_resolve):
        self.request.path = "/webcaf/no-such-page/"
        self.request.path_info = "/no-such-page/"
        self.request.urlconf = "custom.urls"
        self.request.user = make_user(authenticated=False)

        self.middleware(self.request)

        mock_resolve.assert_called_once_with("/no-such-page/", urlconf="custom.urls")
