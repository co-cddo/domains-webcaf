import json
import os
import subprocess
import sys
import unittest

DUMMY_CF_KEY = "dummy-cf-key-value"

# Runs in a fresh interpreter, because Sentry is set up when the settings
# module is imported and only when SENTRY_DSN is set. Sentry's transport is
# replaced with one that keeps what would be sent, so nothing leaves the test.
PROBE = """
import io, json, sys
from unittest.mock import patch

patch("environ.Env.read_env").start()
patch("dotenv.load_dotenv").start()

import sentry_sdk
from sentry_sdk.transport import Transport

sent = []


class CapturingTransport(Transport):
    def capture_envelope(self, envelope):
        for item in envelope.items:
            payload = item.payload.json
            if payload is None:
                payload = json.loads(item.payload.get_bytes())
            sent.append({"type": item.headers.get("type"), "payload": payload})


real_init = sentry_sdk.init
options = {}


def init(**kwargs):
    options.update(kwargs)
    return real_init(transport=CapturingTransport, **kwargs)


with patch("sentry_sdk.init", init):
    import webcaf.settings as settings

import django

django.setup()

from django.http import HttpResponse
from django.test import override_settings
from django.urls import path
from django.core.handlers.wsgi import WSGIHandler


def ok(request):
    return HttpResponse("ok")


def boom(request):
    raise RuntimeError("boom")


def handler500(request):
    # A plain error page: the real one needs the application's URLs.
    return HttpResponse("error", status=500)


urlpatterns = [path("ok/", ok), path("boom/", boom), path("", ok)]


def call(app, pathname, user_agent):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": pathname,
        "SERVER_NAME": "testserver",
        "SERVER_PORT": "80",
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(b""),
        "wsgi.errors": sys.stderr,
        "HTTP_HOST": "testserver",
        "HTTP_USER_AGENT": user_agent,
        "HTTP_X_CF_KEY": "%(cf_key)s",
    }
    try:
        b"".join(app(environ, lambda status, headers, exc_info=None: None))
    except Exception:
        pass


with override_settings(ROOT_URLCONF=__name__, MIDDLEWARE=[], ALLOWED_HOSTS=["*"], DEBUG=False):
    app = WSGIHandler()
    call(app, "/ok/", "Mozilla/5.0")
    call(app, "/", "ELB-HealthChecker/2.0")
    call(app, "/boom/", "Mozilla/5.0")
    sentry_sdk.flush()

sampler = options["traces_sampler"]


def rate(user_agent):
    return sampler(
        {
            "transaction_context": {"name": "generic WSGI request"},
            "wsgi_environ": {"HTTP_USER_AGENT": user_agent},
        }
    )


print(
    "RESULT"
    + json.dumps(
        {
            "options": sorted(options),
            "health_check_rate": rate("ELB-HealthChecker/2.0"),
            "normal_rate": rate("Mozilla/5.0"),
            "sent": sent,
        },
        default=str,
    )
)
"""


def run_with_sentry():
    env = os.environ.copy()
    env["SENTRY_DSN"] = "https://public@sentry.invalid/1"
    env["ENVIRONMENT"] = "prod"  # prod samples every trace, so the normal request is always sent
    result = subprocess.run(
        [sys.executable, "-c", PROBE % {"cf_key": DUMMY_CF_KEY}],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    line = next(line for line in result.stdout.splitlines() if line.startswith("RESULT"))
    return json.loads(line[len("RESULT") :])


def spans(result):
    found = []
    for item in result["sent"]:
        if item["type"] == "span":
            found.extend(item["payload"].get("items", [item["payload"]]))
    return found


class SentrySettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.result = run_with_sentry()

    def test_sentry_starts_with_the_span_and_event_filters(self):
        options = self.result["options"]

        self.assertIn("before_send", options)
        self.assertIn("before_send_span", options)
        self.assertIn("traces_sampler", options)
        # Removed in sentry-sdk 3; passing it again would bring back the type error.
        self.assertNotIn("before_send_transaction", options)

    def test_health_checks_are_not_traced_and_other_requests_are(self):
        self.assertEqual(self.result["health_check_rate"], 0.0)
        self.assertEqual(self.result["normal_rate"], 1.0)

        request_spans = [span for span in spans(self.result) if "http.request.method" in span.get("attributes", {})]
        user_agents = {span["attributes"]["http.request.header.user-agent"]["value"][0] for span in request_spans}
        self.assertEqual(user_agents, {"Mozilla/5.0"})
        self.assertEqual(len(request_spans), 2)

    def test_x_cf_key_is_not_sent_in_spans_or_events(self):
        self.assertTrue(spans(self.result), "expected the normal requests to be traced")
        for span in spans(self.result):
            self.assertNotIn("http.request.header.x-cf-key", span.get("attributes", {}))

        events = [item["payload"] for item in self.result["sent"] if item["type"] == "event"]
        self.assertTrue(events, "expected the failing request to send an error event")
        for event in events:
            headers = {name.lower() for name in event.get("request", {}).get("headers", {})}
            self.assertNotIn("x-cf-key", headers)

        self.assertNotIn(DUMMY_CF_KEY, json.dumps(self.result["sent"]))
