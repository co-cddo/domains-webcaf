from behave import given, then, when
from playwright.sync_api import expect

from features.util import run_async_orm


def import_snapshot():
    from django.contrib.auth.models import User

    from webcaf.webcaf.models import AllowedEmailDomain, Organisation, OrganisationEmailDomain, UserProfile

    models = (
        Organisation,
        Organisation.history.model,
        AllowedEmailDomain,
        AllowedEmailDomain.history.model,
        OrganisationEmailDomain,
        OrganisationEmailDomain.history.model,
        User,
        UserProfile,
        UserProfile.history.model,
    )
    return {model._meta.label_lower: list(model.objects.order_by(model._meta.pk.name).values()) for model in models}


@given("the council CSV feature fixtures are clear")
def clear_council_import_fixtures(context):
    def clear():
        from webcaf.webcaf.models import AllowedEmailDomain, Organisation

        Organisation.objects.filter(
            name__in=["CSV Test Council", "CSV Renamed Council", "CSV Test Combined Authority", "CSV Test GLA"]
        ).delete()
        AllowedEmailDomain.objects.filter(
            domain__in=["cs681-shared.gov.uk", "cs681-new.gov.uk", "cs868-gla.gov.uk"]
        ).delete()

    run_async_orm(clear)


@given('the council CSV importer has only the permissions "{permissions}"')
def set_council_import_permissions(context, permissions):
    def configure():
        from django.contrib.auth.models import Permission, User

        codenames = {value.strip() for value in permissions.split(",")}
        granted = Permission.objects.filter(content_type__app_label="webcaf", codename__in=codenames)
        assert granted.count() == len(codenames)
        user = User.objects.get(username="admin2")
        user.is_superuser = False
        user.save(update_fields=["is_superuser"])
        user.groups.clear()
        user.user_permissions.set(granted)

    run_async_orm(configure)


@when("upload this council CSV:")
def upload_council_csv(context, *, preview=False):
    context.csv_before_upload = run_async_orm(import_snapshot)
    context.page.goto(context.config.userdata["base_url"] + "/admin/webcaf/organisation/import-org-csv/")
    context.page.locator("#csv_file").set_input_files(
        {
            "name": "councils.csv",
            "mimeType": "text/csv",
            "buffer": context.text.encode("utf-8"),
        }
    )
    context.page.get_by_role("button", name="Preview only" if preview else "Validate and import", exact=True).click()


@when("preview this council CSV:")
def preview_council_csv(context):
    upload_council_csv(context, preview=True)


@then("the GLA CSV record is stored as Council with its own subtype")
def check_imported_gla(context):
    def check():
        from webcaf.webcaf.models import Organisation

        gla = Organisation.objects.get(gss_code="E61000001")
        assert gla.name == "CSV Test GLA"
        assert gla.organisation_type == "council"
        assert gla.council_subtype == "Greater London Authority"

    run_async_orm(check)
    expect(context.page.get_by_role("cell", name="Greater London Authority", exact=True)).to_be_visible()


@then("the council CSV preview shows GLA without saving")
def check_gla_preview(context):
    expect(context.page.get_by_role("heading", name="Preview only — nothing saved", exact=True)).to_be_visible()
    expect(context.page.get_by_role("cell", name="Greater London Authority", exact=True)).to_be_visible()
    expect(context.page.get_by_role("cell", name="Would create", exact=True)).to_be_visible()
    expect(context.page.get_by_role("link", name="CSV Test GLA", exact=True)).to_have_count(0)


@then('the council import reports "{summary}"')
def check_council_import_summary(context, summary):
    expect(context.page.locator(".module > p").filter(has_text=summary)).to_have_count(1)


@then('the council import shows error "{message}"')
def check_council_import_error(context, message):
    expect(context.page.locator(".errorlist")).to_contain_text(message)


@then("the council CSV upload changed no records")
def check_council_import_unchanged(context):
    assert run_async_orm(import_snapshot) == context.csv_before_upload


@when("the imported council Admin edit page is opened in another tab")
def open_council_admin_tab(context):
    def council_id():
        from webcaf.webcaf.models import Organisation

        return Organisation.objects.get(gss_code="E06000001").pk

    pk = run_async_orm(council_id)
    context.council_admin_context = context.browser.new_context(storage_state=context.page.context.storage_state())
    context.council_admin_page = context.council_admin_context.new_page()
    context.council_admin_page.goto(context.config.userdata["base_url"] + f"/admin/webcaf/organisation/{pk}/change/")
    expect(context.council_admin_page.locator("#id_revision")).to_have_attribute("type", "hidden")


@when('the old council Admin form is saved with name "{name}"')
def save_old_council_admin_form(context, name):
    context.csv_before_admin_save = run_async_orm(import_snapshot)
    context.council_admin_page.locator("#id_name").fill(name)
    context.council_admin_page.locator('[name="_save"]').click()


@then("the stale council Admin save is rejected without changing any records")
def check_stale_council_admin_save(context):
    try:
        expect(context.council_admin_page.locator(".errorlist.nonfield")).to_contain_text(
            "This organisation changed while you were editing. Reload the page"
        )
        assert run_async_orm(import_snapshot) == context.csv_before_admin_save
    finally:
        context.council_admin_context.close()


@then("the council CSV upload changed no users or profiles")
def check_council_import_users_unchanged(context):
    after = run_async_orm(import_snapshot)
    for model in ("auth.user", "webcaf.userprofile", "webcaf.historicaluserprofile"):
        assert after[model] == context.csv_before_upload[model]


@then("the council CSV records have the expected subtypes and shared domain")
def check_imported_councils(context):
    def check():
        from webcaf.webcaf.models import AllowedEmailDomain, Organisation, OrganisationEmailDomain

        councils = list(Organisation.objects.filter(gss_code__in=["E06000001", "E47000001"]).order_by("gss_code"))
        assert len(councils) == 2
        assert all(council.organisation_type == "council" for council in councils)
        assert [council.council_subtype for council in councils] == ["Unitary authority", "Combined authority"]
        assert AllowedEmailDomain.objects.filter(domain="cs681-shared.gov.uk").count() == 1
        assert (
            OrganisationEmailDomain.objects.filter(
                organisation__in=councils, domain__domain="cs681-shared.gov.uk"
            ).count()
            == 2
        )
        return {council.gss_code: council.pk for council in councils}

    context.csv_imported_ids = run_async_orm(check)
    expect(context.page.get_by_role("cell", name="Unitary authority", exact=True)).to_be_visible()
    expect(context.page.get_by_role("cell", name="Combined authority", exact=True)).to_be_visible()


@then("the council CSV rename preserves organisation IDs and domain links")
def check_imported_council_rename(context):
    def check():
        from webcaf.webcaf.models import Organisation, OrganisationEmailDomain

        councils = list(Organisation.objects.filter(gss_code__in=context.csv_imported_ids))
        assert {council.gss_code: council.pk for council in councils} == context.csv_imported_ids
        assert Organisation.objects.get(gss_code="E06000001").name == "CSV Renamed Council"
        assert (
            OrganisationEmailDomain.objects.filter(
                organisation__in=councils, domain__domain="cs681-shared.gov.uk"
            ).count()
            == 2
        )

    run_async_orm(check)
