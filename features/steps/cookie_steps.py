import re
import time

from behave import step, then
from playwright.sync_api import expect

RADIO_LABELS = {
    "true": "Use cookies that measure my website use",
    "false": "Do not use cookies that measure my website use",
}
ANALYTICS_URL = re.compile(r"https://[^/]*(?:googletagmanager\.com|google-analytics\.com|analytics\.google\.com)/")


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
        if cookie["name"] in ("cookies_preference_set", "cookies_accepted")
    ]
    browser_context = context.browser.new_context()
    try:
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


@then("analytics requests follow the saved cookie preference")
def analytics_consent(context):
    browser_context = context.browser.new_context()
    requests = []

    def record_analytics(route):
        requests.append(route.request.url)
        route.fulfill(status=200, content_type="application/javascript", body="")

    browser_context.route(ANALYTICS_URL, record_analytics)
    try:
        page = browser_context.new_page()
        page.goto(context.config.userdata["base_url"] + "/")
        page.wait_for_load_state("networkidle")
        assert not requests, "Analytics must not load before a choice"
        page.get_by_role("button", name="Reject analytics cookies").click()
        page.wait_for_load_state("networkidle")
        assert not requests, "Analytics must not load after rejection"
        page.get_by_role("radio", name=RADIO_LABELS["true"], exact=True).check()
        page.get_by_role("button", name="Save cookie settings").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator("#activated-analytics-script")).to_have_count(1)
        assert requests, "Analytics must load on the settings page after acceptance"
        requests.clear()
        page.get_by_role("radio", name=RADIO_LABELS["false"], exact=True).check()
        page.get_by_role("button", name="Save cookie settings").click()
        page.wait_for_load_state("networkidle")
        assert not requests, "Analytics must not reload after withdrawing consent"
        expect(page.locator("#activated-analytics-script")).to_have_count(0)
        page.get_by_role("link", name="Get help", exact=True).click()
        page.wait_for_load_state("networkidle")
        assert not requests, "Rejection must apply to other pages too"
    finally:
        browser_context.close()
