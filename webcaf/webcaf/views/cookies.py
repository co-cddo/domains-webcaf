from urllib.parse import urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.contrib import messages
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import FormView

from webcaf.webcaf.forms.cookies import CookieSettingsForm
from webcaf.webcaf.utils.cookies import get_analytics_preference, get_google_analytics_config


class CookieSettingsView(FormView):
    template_name = "cookies.html"
    form_class = CookieSettingsForm
    success_url = reverse_lazy("cookies")

    def get_initial(self):
        return {"analytics": get_analytics_preference(self.request.COOKIES)}

    def get_return_url(self):
        """Carry the original page through the form, never an external destination."""
        destination = self.request.POST.get(
            "return_to", self.request.GET.get("return_to", self.request.META.get("HTTP_REFERER", ""))
        ).strip()
        if url_has_allowed_host_and_scheme(
            destination, allowed_hosts={self.request.get_host()}, require_https=self.request.is_secure()
        ):
            parsed = urlsplit(destination)
            path = parsed.path or "/"
            if path.startswith("/") and path.rstrip("/") != reverse("cookies").rstrip("/"):
                return_url = urlunsplit(("", "", path, parsed.query, parsed.fragment))
                # Removing the host can turn slash/backslash paths into external links.
                if url_has_allowed_host_and_scheme(return_url, allowed_hosts=set()):
                    return return_url
        return reverse("index")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cookie_return_url"] = self.get_return_url()
        return context

    def get_success_url(self):
        # Preserve the origin across the redirect, refreshes and subsequent saves.
        destination = self.get_return_url()
        success_url = super().get_success_url()
        if destination == reverse("index"):
            return success_url
        return f"{success_url}?{urlencode({'return_to': destination})}"

    def form_valid(self, form):
        messages.success(self.request, "Your cookie settings were saved", extra_tags="cookie-settings")
        response = super().form_valid(form)
        preference = form.cleaned_data["analytics"]
        for name, value in {
            "cookies_preference_set": "true",
            "cookies_accepted": preference,
        }.items():
            response.set_cookie(
                name,
                value,
                max_age=settings.COOKIE_PREFERENCE_MAX_AGE,
                path="/",
                secure=settings.SESSION_COOKIE_SECURE or self.request.is_secure(),
                samesite="Lax",
            )

        measurement_id, analytics_type = get_google_analytics_config()
        if preference == "false" and analytics_type == "ga4":
            for name in ("_ga", f"_ga_{measurement_id.removeprefix('G-')}"):
                response.delete_cookie(name, path="/")

        return response
