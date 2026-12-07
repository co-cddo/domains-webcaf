"""
Authentication module for webcaf application.

This module provides OpenID Connect (OIDC) authentication backend and middleware
for enforcing authentication requirements across the application.
"""

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpRequest
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse
from govuk_onelogin_django.backends import OneLoginBackend as BaseOneLoginBackend
from govuk_onelogin_django.types import UserInfo
from govuk_onelogin_django.utils import get_client, get_userinfo, has_valid_token
from mozilla_django_oidc.auth import OIDCAuthenticationBackend

from webcaf.webcaf.models import AllowedEmailDomain
from webcaf.webcaf.utils import mask_email

EMAIL_DOMAIN_REJECTED_SESSION_KEY = "email_domain_rejected"


class OIDCBackend(OIDCAuthenticationBackend):
    """
    Custom OIDC authentication backend for creating and updating local user representations.

    This backend extends mozilla_django_oidc's OIDCAuthenticationBackend to handle
    user creation and updates based on claims received from the OIDC provider during
    SSO authentication.

    Attributes:
        logger: Logger instance for tracking authentication events.
    """

    logger = logging.getLogger("OIDCBackend")

    def create_user(self, claims):
        """
        Create a new local user based on OIDC claims.

        Extracts user information from the OIDC claims and creates a Django user
        with email as the username. The user's first and last names are populated
        from the claims if available.

        Args:
            claims (dict): Dictionary of OIDC claims containing user information.
                Expected keys include 'email', 'given_name', 'family_name', and 'name'.

        Returns:
            User | None: The newly created Django user, or None when its email domain is not approved
                or its username is already in use.

        Example claims structure:
            {
                'email': 'user@example.com',
                'given_name': 'John',
                'family_name': 'Doe',
                'name': 'John Doe'
            }
        """
        user_email = claims.get("email")
        if not AllowedEmailDomain.allows_email(user_email):
            self.logger.warning(mask_email(f"Rejected automatic OIDC user creation for {user_email}"))
            self.request.session[EMAIL_DOMAIN_REJECTED_SESSION_KEY] = True
            return None

        # A username-only match is a collision, not proof of account ownership.
        if self.UserModel.objects.filter(username__iexact=user_email).exists():
            self.logger.warning("Rejected automatic OIDC user creation because the username is already in use")
            return None

        self.logger.info(mask_email(f"Create user for {user_email}"))
        first_name = claims.get("given_name", claims.get("name", ""))
        last_name = claims.get("family_name", "")
        user = self.UserModel.objects.create_user(
            user_email, email=user_email, is_staff=False, first_name=first_name, last_name=last_name
        )
        self.logger.info(mask_email(f"Created user {user.pk} {user.email}"))
        return user

    def filter_users_by_claims(self, claims):
        """Return all users matching the specified email."""
        email = claims.get("email")
        if not email:
            return self.UserModel.objects.none()
        if settings.SSO_MODE == "internal-access":
            # Existing accounts may have a username that differs from their email.
            # Return every match so the OIDC library rejects ambiguous identities.
            return self.UserModel.objects.filter(email__iexact=email, is_staff=False)
        # We set the username and the email the same value
        # when we create the accounts
        return self.UserModel.objects.filter(username__iexact=email, email__iexact=email, is_staff=False)

    def update_user(self, user, claims):
        """
        Update an existing user's information based on OIDC claims.

        Synchronizes the local user record with any changes from the OIDC provider.
        This method is called during login to ensure user information remains up-to-date.

        Args:
            user (User): The Django user instance to update.
            claims (dict): Dictionary of OIDC claims containing updated user information.
                Expected keys include 'given_name', 'family_name', and 'name'.

        Returns:
            User: The updated Django user instance.

        Note:
            Falls back to existing user values if claims are missing or empty.
        """
        self.logger.info(mask_email(f"User  {user.id} {user.email} logged in to the system"))
        user.first_name = claims.get("given_name", user.first_name) or claims.get("name", user.first_name)
        user.last_name = claims.get("family_name", user.last_name)
        user.save()
        return user


class OneLoginBackend(BaseOneLoginBackend):
    """Create or find non-staff WebCAF users from verified One Login email claims."""

    logger = logging.getLogger("OneLoginBackend")

    def authenticate(self, request: HttpRequest, **credentials):
        client = get_client(request)
        if not has_valid_token(client):
            return None

        profile = get_userinfo(client)
        user = self.get_or_create_user(profile, request)
        if user and self.user_can_authenticate(user):
            self.logger.info(mask_email(f"User {user.pk} {user.email} logged in with GOV.UK One Login"))
            return user

        self.logger.warning("GOV.UK One Login authentication did not resolve to an active WebCAF user")
        return None

    def get_or_create_user(self, profile: UserInfo, request: HttpRequest | None = None):
        subject = profile.get("sub")
        email = profile.get("email")
        if not subject or not email or profile.get("email_verified") is not True:
            self.logger.warning(mask_email(f"GOV.UK One Login returned incomplete or unverified claims for {email}"))
            return None

        email = email.lower()
        user_model = get_user_model()
        matching_users = list(user_model.objects.filter(email__iexact=email, is_staff=False)[:2])
        if len(matching_users) > 1:
            self.logger.warning(mask_email(f"Multiple WebCAF users match One Login email {email}"))
            return None
        if matching_users:
            return matching_users[0]

        if not AllowedEmailDomain.allows_email(email):
            self.logger.warning(mask_email(f"Rejected automatic One Login user creation for {email}"))
            if request is not None:
                request.session[EMAIL_DOMAIN_REJECTED_SESSION_KEY] = True
            return None

        # A username-only match is a collision, not proof of account ownership.
        if user_model.objects.filter(username__iexact=email).exists():
            self.logger.warning("Rejected automatic One Login user creation because the username is already in use")
            return None

        user = user_model.objects.create_user(username=email, email=email, is_staff=False)
        self.logger.info(mask_email(f"Created user {user.pk} for verified One Login email {email}"))
        return user


class LoginRequiredMiddleware:
    """
    Django middleware that enforces authentication for matched, non-exempt URLs.

    This middleware redirects unauthenticated users to the OIDC authentication
    initialization endpoint, with exceptions for authentication-related URLs,
    static assets, and public pages. Unmatched URLs use Django's normal 404 handling.

    Attributes:
        logger: Logger instance for tracking middleware events.
        exempt_url_prefixes (list): URL path prefixes that don't require authentication.
        exempt_exact_urls (list): Exact URL paths that don't require authentication.
    """

    logger = logging.getLogger("LoginRequiredMiddleware")

    def __init__(self, get_response):
        """
        Initialize the middleware with exempted URLs.

        Args:
            get_response (callable): The next middleware or view in the chain.
        """
        self.get_response = get_response
        authentication_urls = (
            [reverse("one_login:login"), reverse("one_login:callback")]
            if settings.SSO_MODE == "one-login"
            else [
                reverse("oidc_authentication_init"),
                reverse("oidc_authentication_callback"),
                reverse("oidc_logout"),
            ]
        )
        self.exempt_url_prefixes = [
            *authentication_urls,
            # public pages and static assets
            "/assets/",
            "/static/",
            "/media",
            "/public/",
            "/session-expired/",
            "/authentication-error/",
            "/logout/",
        ]
        self.exempt_exact_urls = [
            # index page
            "/",
            "/review/",
            "/review",
            "/peer-review/",
            "/peer-review",
            "/robots.txt",
            "/sitemap.xml",
        ]

    def __call__(self, request):
        """
        Process the request and enforce authentication requirements.

        Checks if the user is authenticated or if the requested path is exempted or unresolved.
        Unauthenticated requests to matched, non-exempted paths are redirected to the
        OIDC authentication flow.

        Args:
            request: Django HTTP request object.

        Returns:
            HttpResponse: Either the response from the next middleware/view or
                a redirect to the authentication initialization endpoint.
        """
        if (
            not any(request.path.startswith(url) for url in self.exempt_url_prefixes)
            and request.path not in self.exempt_exact_urls
        ):
            # Missing pages are public errors, not protected views. Let Django render
            # the 404 (or CommonMiddleware add a trailing slash) without starting login.
            try:
                resolve(request.path_info, urlconf=getattr(request, "urlconf", None))
            except Resolver404:
                return self.get_response(request)

            # you need to be authenticated to access any page outside the non secure list
            if not request.user.is_authenticated or request.user.is_anonymous:
                if request.path == reverse("verify-2fa-token"):
                    # The only possibility of this happening is that the session timing out
                    # while the user is trying to submit the 2FA token.
                    # So, reset the flow and get a new token
                    self.logger.info("Session expired while submitting 2FA token. Redirecting to session-expired")
                    return redirect("session-expired")

                # Decide on the form of authentication based on the accessed url path
                # Let the admin screen handle the authentication if not authenticated yet
                if request.path.startswith("/admin"):
                    return self.get_response(request)

                self.logger.debug("Force authentication for %s", request.path)
                return redirect(settings.LOGIN_URL)

            # If the user is authenticated, check if they're verified'
            if not settings.ENABLED_2FA:
                # handle the local dev for when 2FA is disabled
                self.logger.debug("Allowing access for local development or testing")
                return self.get_response(request)
            elif not request.user.is_verified() and not request.path == reverse("verify-2fa-token"):
                from webcaf.webcaf.models import Settings

                admin_verification_enabled = Settings.get_instance().admin_verification_enabled
                if not request.user.is_staff or admin_verification_enabled:
                    # Any other unverified user access to urls is redirected to the verification page
                    verify_url = reverse("verify-2fa-token")
                    return redirect(verify_url)

        self.logger.debug(
            "Allowing access to %s, authenticated %s is_staff %s",
            request.path,
            request.user.is_authenticated,
            request.user.is_staff,
        )
        return self.get_response(request)
