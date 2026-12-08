import os
import re
import time

from behave import step, then
from playwright.sync_api import expect

from features.util import ANALYTICS_URL

RADIO_LABELS = {
    "true": "Use cookies that measure my website use",
    "false": "Do not use cookies that measure my website use",
}
ANALYTICS_STORAGE_KEY = "webcaf_analytics_previous_page"
GA4_TEST_TAG = """
(() => {
  const measurementId = new URL(document.currentScript.src).searchParams.get('id');
  window.webcafTestAnalytics = eventName => {
    if (window[`ga-disable-${measurementId}`]) {
      return;
    }
    document.cookie = '_ga=test; path=/';
    document.cookie = `_ga_${measurementId.slice(2)}=test; path=/`;
    return fetch(`https://www.google-analytics.com/g/collect?en=${eventName}`, { mode: 'no-cors' });
  };
  window.webcafTestAnalytics('page_view');
})();
"""


@then("the cookie notice is below the service navigation and above the phase banner")
def notice_position(context):
    page = context.page
    banner = page.locator("#cookie-banner")
    expect(banner).to_be_visible()
    expect(banner.get_by_role("heading")).to_have_text("Cookies on Assess and manage your council’s cyber resilience")
    navigation_box = page.locator(".govuk-service-navigation").bounding_box()
    banner_box = banner.bounding_box()
    phase_box = page.locator(".govuk-phase-banner").bounding_box()
    assert navigation_box["y"] + navigation_box["height"] <= banner_box["y"]
    assert banner_box["y"] + banner_box["height"] <= phase_box["y"]


@step("I reopen the Start page")
def reopen_start(context):
    context.page.goto(context.config.userdata["base_url"] + "/")


@step("I open cookie settings")
def open_settings(context):
    context.page.goto(context.config.userdata["base_url"] + "/public/cookies/")


@step('I navigate directly to "{path}"')
def navigate_cookie_entry(context, path):
    context.cookie_origin_path = path
    context.page.goto(context.config.userdata["base_url"] + path)


@step("I refresh cookie settings")
def refresh_settings(context):
    context.page.reload()


@then("the cookie notice is absent")
def notice_absent(context):
    expect(context.page.locator("#cookie-banner")).to_have_count(0)


@step('I choose analytics preference "{preference}"')
def choose_preference(context, preference):
    context.page.get_by_role("radio", name=RADIO_LABELS[preference], exact=True).check()


@then('the analytics preference "{preference}" is saved and confirmed')
def saved_and_confirmed(context, preference):
    page = context.page
    cookies_url = re.escape(context.config.userdata["base_url"] + "/public/cookies/")
    expect(page).to_have_url(re.compile(rf"{cookies_url}(?:\?.*)?$"))
    banner = page.locator("#success-banner")
    expect(banner).to_be_visible()
    expect(banner).to_have_attribute("role", "alert")
    expect(banner.get_by_role("heading", name="Your cookie settings were saved")).to_be_visible()
    expect(banner).to_contain_text(
        "Government services may set additional cookies and, if so, will have their own cookie policy and banner."
    )
    expect(page.get_by_role("radio", name=RADIO_LABELS[preference], exact=True)).to_be_checked()
    expect(page.locator("#cookie-banner")).to_have_count(0)
    cookies = {cookie["name"]: cookie for cookie in page.context.cookies()}
    assert cookies["cookies_preference_set"]["value"] == "true"
    assert cookies["cookies_accepted"]["value"] == preference
    assert cookies["cookies_accepted"]["expires"] > time.time()


@then("the confirmation links back to the Start page")
def confirmation_returns_to_start(context):
    expect(context.page.locator("#cookie-success-back-link")).to_have_attribute("href", "/")


@step("I open the help page before cookie settings")
def open_cookie_origin(context):
    context.cookie_origin_path = "/public/help/?source=cookie-test"
    context.page.goto(context.config.userdata["base_url"] + context.cookie_origin_path)


@then("the confirmation links back to the originating page")
def confirmation_returns_to_origin(context):
    expect(context.page.locator("#cookie-success-back-link")).to_have_attribute("href", context.cookie_origin_path)


@step("I follow the cookie confirmation return link")
def follow_cookie_return_link(context):
    context.page.get_by_role("link", name="Go back to the page you were looking at", exact=True).click()


@then("I am back on the originating page")
def back_on_cookie_origin(context):
    expect(context.page).to_have_url(context.config.userdata["base_url"] + context.cookie_origin_path)


@then('the analytics radio "{preference}" is selected without a confirmation')
def selected_without_confirmation(context, preference):
    expect(context.page.get_by_role("radio", name=RADIO_LABELS[preference], exact=True)).to_be_checked()
    expect(context.page.locator("#success-banner")).to_have_count(0)


@then("cookie settings has no selection or confirmation")
def unselected_settings(context):
    cookies_url = re.escape(context.config.userdata["base_url"] + "/public/cookies/")
    expect(context.page).to_have_url(re.compile(rf"{cookies_url}(?:\?.*)?$"))
    expect(context.page.get_by_role("heading", name="Cookies", exact=True)).to_be_visible()
    expect(context.page.get_by_role("heading", name="Essential cookies", exact=True)).to_be_visible()
    expect(context.page.get_by_role("heading", name="Analytics cookies (optional)", exact=True)).to_be_visible()
    for label in RADIO_LABELS.values():
        expect(context.page.get_by_role("radio", name=label, exact=True)).not_to_be_checked()
    expect(context.page.get_by_role("button", name="Save cookie settings")).to_be_visible()
    expect(context.page.locator("#success-banner")).to_have_count(0)
    expect(context.page.locator("#cookie-banner")).to_have_count(0)


@then("no analytics preference has been saved")
def no_preference(context):
    names = {cookie["name"] for cookie in context.page.context.cookies()}
    assert "cookies_preference_set" not in names
    assert "cookies_accepted" not in names


@then("cookie settings asks for an analytics choice")
def choice_required(context):
    expect(context.page.locator(".govuk-error-summary")).to_contain_text("Select whether to use analytics cookies")
    expect(context.page.locator("#id_analytics_error")).to_contain_text("Select whether to use analytics cookies")
    expect(context.page.locator("#success-banner")).to_have_count(0)


@then('the cookie journey works without JavaScript for "{preference}"')
def without_javascript(context, preference):
    browser_context = context.browser.new_context(java_script_enabled=False)
    try:
        page = browser_context.new_page()
        origin = context.config.userdata["base_url"] + "/public/help/?source=no-javascript"
        page.goto(origin)
        action = "Accept" if preference == "true" else "Reject"
        page.get_by_role("button", name=f"{action} analytics cookies").click()
        expect(page.locator("#success-banner")).to_be_visible()
        expect(page.get_by_role("radio", name=RADIO_LABELS[preference], exact=True)).to_be_checked()
        other = "false" if preference == "true" else "true"
        page.get_by_role("radio", name=RADIO_LABELS[other], exact=True).check()
        page.get_by_role("button", name="Save cookie settings").click()
        expect(page.locator("#success-banner")).to_be_visible()
        expect(page.get_by_role("radio", name=RADIO_LABELS[other], exact=True)).to_be_checked()
        page.get_by_role("link", name="Go back to the page you were looking at", exact=True).click()
        expect(page).to_have_url(origin)
        expect(page.locator("#cookie-banner")).to_have_count(0)
    finally:
        browser_context.close()


@then('the preference "{preference}" survives a new browser session')
def persistent_preference(context, preference):
    cookies = [
        cookie
        for cookie in context.page.context.cookies()
        if cookie["name"] in ("cookies_preference_set", "cookies_accepted") and cookie["expires"] > time.time()
    ]
    browser_context = context.browser.new_context()
    try:
        browser_context.route(ANALYTICS_URL, lambda route: route.abort())
        browser_context.add_cookies(cookies)
        page = browser_context.new_page()
        page.goto(context.config.userdata["base_url"] + "/")
        expect(page.locator("#cookie-banner")).to_have_count(0)
        page.get_by_role("link", name="Cookies", exact=True).click()
        expect(page.get_by_role("radio", name=RADIO_LABELS[preference], exact=True)).to_be_checked()
        expect(page.locator("#success-banner")).to_have_count(0)
    finally:
        browser_context.close()


@then("the cookie journey works on a narrow screen with a keyboard")
def narrow_keyboard_journey(context):
    browser_context = context.browser.new_context(viewport={"width": 320, "height": 800})
    try:
        page = browser_context.new_page()
        page.goto(context.config.userdata["base_url"] + "/")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.get_by_role("link", name="View cookies", exact=True).focus()
        page.keyboard.press("Enter")
        radio = page.get_by_role("radio", name=RADIO_LABELS["true"], exact=True)
        radio.focus()
        page.keyboard.press("Space")
        page.keyboard.press("ArrowDown")
        expect(page.get_by_role("radio", name=RADIO_LABELS["false"], exact=True)).to_be_checked()
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name="Save cookie settings")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.locator("#success-banner")).to_be_visible()
        expect(page.locator("#success-banner")).to_be_focused()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    finally:
        browser_context.close()


@then('analytics requests follow the saved cookie preference after banner "{action}"')
def analytics_consent(context, action):
    browser_context = context.browser.new_context()
    requests = []
    base_url = context.config.userdata["base_url"]
    measurement_id = os.environ["GOOGLE_ANALYTICS_ID"]
    analytics_cookies = {"_ga", f"_ga_{measurement_id.removeprefix('G-')}"}
    opt_out = f'window["ga-disable-{measurement_id}"] === true'

    def record_analytics(route):
        url = route.request.url
        requests.append(url)
        if "/gtag/js?" in url:
            route.fulfill(status=200, content_type="application/javascript", body=GA4_TEST_TAG)
        else:
            route.fulfill(status=204)

    browser_context.route(ANALYTICS_URL, record_analytics)
    try:
        page = browser_context.new_page()
        page.goto(base_url + "/")
        page.wait_for_load_state("networkidle")
        assert not requests, "Analytics must not load before a choice"
        assert analytics_cookies.isdisjoint(cookie["name"] for cookie in browser_context.cookies())
        assert page.evaluate("key => sessionStorage.getItem(key)", ANALYTICS_STORAGE_KEY) is None

        page.get_by_role("button", name=f"{action} analytics cookies").click()
        if action == "Reject":
            page.wait_for_load_state("networkidle")
            assert not requests, "Analytics must not load after rejection"
            page.get_by_role("radio", name=RADIO_LABELS["true"], exact=True).check()
            page.get_by_role("button", name="Save cookie settings").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator("#activated-analytics-script")).to_have_count(1)
        assert any(f"/gtag/js?id={measurement_id}" in url for url in requests)
        assert any("/g/collect?en=page_view" in url for url in requests)
        assert analytics_cookies.issubset(cookie["name"] for cookie in browser_context.cookies())
        assert page.evaluate("key => sessionStorage.getItem(key)", ANALYTICS_STORAGE_KEY)

        browser_context.add_cookies([{"name": "_ga_OTHERSTREAM", "value": "keep", "url": base_url}])
        other_page = browser_context.new_page()
        other_page.goto(base_url + "/")
        other_page.wait_for_load_state("networkidle")
        assert other_page.evaluate("key => sessionStorage.getItem(key)", ANALYTICS_STORAGE_KEY)
        assert not other_page.evaluate(opt_out)

        requests.clear()
        page.get_by_role("radio", name=RADIO_LABELS["false"], exact=True).check()
        save_button = page.get_by_role("button", name="Save cookie settings")
        # Pause at the submit event so we can probe the tag in the original document.
        save_button.evaluate(
            "button => button.form.addEventListener('submit', event => event.preventDefault(), { once: true })"
        )
        save_button.click()
        assert page.evaluate(opt_out), "The still-loaded tag must stop before navigation"
        assert page.evaluate("Cookies.get('cookies_accepted')") == "true"
        page.evaluate("() => window.webcafTestAnalytics('withdrawal_probe')")
        assert not requests, "Withdrawing must stop requests from the submitting page"

        with page.expect_event("domcontentloaded"):
            save_button.click()

        expect(page.locator("#success-banner")).to_be_visible()
        page.wait_for_load_state("networkidle")
        assert not requests, "Analytics must not reload after withdrawing consent"
        expect(page.locator("#activated-analytics-script")).to_have_count(0)
        cookie_values = {cookie["name"]: cookie["value"] for cookie in browser_context.cookies()}
        assert cookie_values["cookies_accepted"] == "false"
        assert cookie_values["_ga_OTHERSTREAM"] == "keep"
        assert analytics_cookies.isdisjoint(cookie_values)
        assert page.evaluate("key => sessionStorage.getItem(key)", ANALYTICS_STORAGE_KEY) is None

        other_page.wait_for_function(opt_out)
        other_page.evaluate("() => window.webcafTestAnalytics('other_tab_probe')")
        assert other_page.evaluate("key => sessionStorage.getItem(key)", ANALYTICS_STORAGE_KEY) is None
        page.get_by_role("link", name="Get help", exact=True).click()
        page.wait_for_load_state("networkidle")
        page.go_back()
        page.wait_for_load_state("networkidle")
        assert not requests, "Rejection must apply to other pages too"
        assert analytics_cookies.isdisjoint(cookie["name"] for cookie in browser_context.cookies())
    finally:
        browser_context.close()


@then("analytics stays off without a valid saved choice")
def invalid_analytics_preference(context):
    base_url = context.config.userdata["base_url"]
    expired = time.time() - 60
    for marker, choice, expiry in [(None, "true", None), ("true", "invalid", None), ("true", "true", expired)]:
        browser_context = context.browser.new_context()
        requests = []

        def record_analytics(route):
            requests.append(route.request.url)
            route.abort()

        browser_context.route(ANALYTICS_URL, record_analytics)
        try:
            browser_context.add_cookies([{"name": "cookies_accepted", "value": choice, "url": base_url}])
            if marker is not None:
                cookie = {"name": "cookies_preference_set", "value": marker, "url": base_url}
                if expiry is not None:
                    cookie["expires"] = expiry
                browser_context.add_cookies([cookie])
            page = browser_context.new_page()
            page.goto(base_url + "/")
            page.wait_for_load_state("networkidle")
            expect(page.locator("#cookie-banner")).to_be_visible()
            assert not requests, "Analytics must not load without a valid consent pair"
        finally:
            browser_context.close()


@then('the saved system is "{system}" and analytics is still rejected')
def saved_system_with_analytics_rejected(context, system):
    page = context.page
    expect(page.locator("#system_id option:checked")).to_have_text(system)
    expect(page.locator("#activated-analytics-script")).to_have_count(0)
    assert {cookie["name"]: cookie["value"] for cookie in page.context.cookies()}["cookies_accepted"] == "false"
