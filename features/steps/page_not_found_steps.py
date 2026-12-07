from behave import then, when
from playwright.sync_api import expect


@when("the user visits a page that does not exist")
def visit_missing_page(context):
    context.page_response = context.page.goto(context.config.userdata["base_url"] + "/no-such-page/")


@then("the page response status is {status:d}")
def check_page_response_status(context, status):
    assert context.page_response.status == status


@then("the approved page not found guidance is displayed")
def check_not_found_guidance(context):
    main = context.page.get_by_role("main")
    expect(main.get_by_role("heading", name="Page not found", exact=True)).to_be_visible()
    for guidance in [
        "If you typed the web address, check it is correct.",
        "If you pasted the web address, check you copied the whole address.",
        "If the web address is correct, or you selected a link or button, email caf@localdigital.gov.uk.",
    ]:
        expect(main.get_by_text(guidance, exact=True)).to_be_visible()
    expect(main.get_by_role("link", name="caf@localdigital.gov.uk")).to_have_attribute(
        "href", "mailto:caf@localdigital.gov.uk"
    )
    expect(context.page).to_have_title("Page not found  - Assess and manage your council's cyber resilience - GOV.UK")


@then('the error recovery link is "{label}" with destination "{destination}"')
def check_error_recovery_link(context, label, destination):
    main = context.page.get_by_role("main")
    expect(main.get_by_role("link", name=label, exact=True)).to_have_attribute("href", destination)
    alternative = "Go to your dashboard" if label == "Go to the start page" else "Go to the start page"
    expect(main.get_by_role("link", name=alternative, exact=True)).to_have_count(0)
