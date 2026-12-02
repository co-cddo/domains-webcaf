import csv
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from io import StringIO
from threading import Event
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, connections
from django.test import Client, RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse

from webcaf.webcaf.admin import OrganisationAdmin
from webcaf.webcaf.models import AllowedEmailDomain, Organisation, OrganisationEmailDomain, UserProfile
from webcaf.webcaf.utils import organisation_importer
from webcaf.webcaf.utils.organisation_importer import (
    CSV_HEADERS,
    UNSUPPORTED_HEADERS,
    OrganisationImportError,
    import_organisations,
)


class OrganisationAdminTest(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.admin = OrganisationAdmin(Organisation, AdminSite())

    def test_displays_and_searches_by_gss_code(self):
        self.assertIn("gss_code", self.admin.list_display)
        self.assertIn("gss_code", self.admin.search_fields)
        matching_organisation = Organisation.objects.create(name="Matching Organisation", gss_code="E06000001")
        Organisation.objects.create(name="Other Organisation", gss_code="E06000002")
        results, _ = self.admin.get_search_results(
            self.factory.get("/admin/webcaf/organisation/"), Organisation.objects.all(), "E06000001"
        )
        self.assertEqual(list(results), [matching_organisation])

    def test_form_allows_gss_code_to_be_edited(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        self.assertIn("gss_code", form_class.base_fields)

    def test_form_shows_clear_invalid_gss_code_error(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        form = form_class(data={"name": "Test Organisation", "organisation_type": "mhclg", "gss_code": "invalid"})
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["gss_code"],
            ["Enter a valid GSS code: one uppercase letter followed by eight digits (for example, E06000001)."],
        )

    def test_form_requires_gss_code_for_council(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        form = form_class(data={"name": "Test Council", "organisation_type": "council", "gss_code": ""})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.non_field_errors(), ["Councils must have a GSS code."])

    def test_form_saves_combined_authority_as_council_with_gss_code(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        form = form_class(
            data={"name": "Test Combined Authority", "organisation_type": "council", "gss_code": "E47000001"}
        )
        self.assertTrue(form.is_valid(), form.errors)
        organisation = form.save()
        self.assertEqual(organisation.organisation_type, "council")
        self.assertEqual(organisation.gss_code, "E47000001")

    def test_form_rejects_a_council_code_not_in_the_ons_list(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        form = form_class(data={"name": "Test Council", "organisation_type": "council", "gss_code": "E08000099"})
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["gss_code"],
            [
                "E08000099 is not the GSS code of an English council, combined authority or "
                "the Greater London Authority in the ONS list. Check the code."
            ],
        )

    def test_form_requires_an_organisation_type(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        form = form_class(data={"name": "Untyped Organisation", "organisation_type": "", "gss_code": ""})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["organisation_type"], ["This field is required."])
        self.assertFalse(Organisation.objects.filter(name="Untyped Organisation").exists())

    def test_form_offers_only_the_three_organisation_types(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        self.assertEqual(
            [choice[0] for choice in form_class.base_fields["organisation_type"].choices if choice[0]],
            ["council", "mhclg", "independent-assurer"],
        )

    def test_form_saves_mhclg_and_independent_assurer_without_gss_code(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        for organisation_type in ["mhclg", "independent-assurer"]:
            with self.subTest(organisation_type=organisation_type):
                form = form_class(
                    data={"name": f"Test {organisation_type}", "organisation_type": organisation_type, "gss_code": ""}
                )
                self.assertTrue(form.is_valid(), form.errors)
                self.assertIsNone(form.save().gss_code)

    def test_form_rejects_normalised_name_conflicts_on_creation(self):
        Organisation.objects.create(name="Test Council", organisation_type="council", gss_code="E06000001")
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        for name in ("test council", "TEST   Council", "Test\tCouncil", "Test\u00a0Council"):
            with self.subTest(name=name):
                form = form_class(data={"name": name, "organisation_type": "council", "gss_code": "E06000002"})
                self.assertFalse(form.is_valid())
                self.assertIn("ignoring case and whitespace", str(form.errors["name"]))
        self.assertEqual(Organisation.objects.count(), 1)

    def test_form_rejects_normalised_name_conflicts_on_rename(self):
        Organisation.objects.create(name="Test Council", organisation_type="council", gss_code="E06000001")
        other = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        form = form_class(
            data={"name": "test  COUNCIL", "organisation_type": "council", "gss_code": other.gss_code}, instance=other
        )
        self.assertFalse(form.is_valid())
        self.assertIn("ignoring case and whitespace", str(form.errors["name"]))
        other.refresh_from_db()
        self.assertEqual(other.name, "Other Council")

    def test_form_excludes_the_current_record_from_normalised_name_checks(self):
        council = Organisation.objects.create(name="Test Council", organisation_type="council", gss_code="E06000001")
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        form = form_class(
            data={
                "name": "test  COUNCIL",
                "organisation_type": "council",
                "gss_code": council.gss_code,
                "revision": form_class(instance=council)["revision"].value(),
            },
            instance=council,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().pk, council.pk)
        self.assertEqual(Organisation.objects.count(), 1)


class OrganisationAdminCouncilSubtypeTest(TestCase):
    def setUp(self):
        self.admin = OrganisationAdmin(Organisation, AdminSite())

    def test_shows_council_subtype_read_only(self):
        self.assertIn("council_subtype", self.admin.readonly_fields)
        self.assertIn("council_subtype", self.admin.list_display)

    def test_displays_council_subtype_or_a_dash(self):
        council = Organisation(name="Kent County Council", organisation_type="council", gss_code="E10000016")
        assurer = Organisation(name="Test Assurer", organisation_type="independent-assurer")
        self.assertEqual(self.admin.council_subtype(council), "County council")
        self.assertEqual(self.admin.council_subtype(assurer), "-")


class OrganisationAdminGLATest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="gla-admin", is_staff=True)
        self.user.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="webcaf",
                codename__in=["add_organisation", "change_organisation", "view_organisation"],
            )
        )
        self.client.force_login(self.user)
        self.url = reverse("admin:webcaf_organisation_add")

    @staticmethod
    def data(**overrides):
        return {
            "name": "Greater London Authority",
            "organisation_type": "council",
            "gss_code": "E61000001",
            "email_domain_links-TOTAL_FORMS": "0",
            "email_domain_links-INITIAL_FORMS": "0",
            "_save": "Save",
            **overrides,
        }

    def test_authorised_staff_can_create_and_update_gla_as_council(self):
        self.assertEqual(self.client.post(self.url, self.data()).status_code, 302)
        gla = Organisation.objects.get(gss_code="E61000001")
        self.assertEqual(gla.organisation_type, "council")
        self.assertEqual(gla.council_subtype, "Greater London Authority")
        change_url = reverse("admin:webcaf_organisation_change", args=[gla.pk])
        response = self.client.get(change_url)
        self.assertContains(response, '<div class="readonly">Greater London Authority</div>', html=True)
        revision = response.context["adminform"].form["revision"].value()
        response = self.client.post(change_url, self.data(name="Greater London Authority (GLA)", revision=revision))
        self.assertEqual(response.status_code, 302)
        gla.refresh_from_db()
        self.assertEqual(gla.name, "Greater London Authority (GLA)")
        self.assertEqual(gla.organisation_type, "council")
        self.assertEqual(gla.gss_code, "E61000001")
        self.assertEqual(gla.history.count(), 2)
        self.assertEqual(gla.history.first().history_user, self.user)

    def test_admin_rejects_london_region_unassigned_gla_and_duplicate_codes(self):
        for code in ["E12000007", "E61000002"]:
            with self.subTest(code=code):
                response = self.client.post(self.url, self.data(gss_code=code))
                self.assertEqual(response.status_code, 200)
                self.assertIn(f"{code} is not the GSS code", str(response.context["adminform"].form.errors["gss_code"]))
        self.assertFalse(Organisation.objects.exists())
        self.client.post(self.url, self.data())
        response = self.client.post(self.url, self.data(name="Duplicate GLA"))
        self.assertIn("already exists", str(response.context["adminform"].form.errors["gss_code"]))
        self.assertEqual(Organisation.objects.count(), 1)


class OrganisationAdminRevisionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(username="admin", email="admin@test.gov.uk")
        self.client.force_login(self.user)
        self.council = Organisation.objects.create(
            name="Test Council", organisation_type="council", gss_code="E06000001"
        )
        self.url = reverse("admin:webcaf_organisation_change", args=[self.council.pk])

    def revision(self, url=None):
        response = self.client.get(url or self.url)
        self.assertContains(response, 'type="hidden" name="revision"')
        return response.context["adminform"].form["revision"].value()

    def post(self, revision):
        return self.client.post(
            self.url,
            {
                "name": "Admin Rename",
                "organisation_type": "council",
                "gss_code": self.council.gss_code,
                "revision": revision,
                "email_domain_links-TOTAL_FORMS": "0",
                "email_domain_links-INITIAL_FORMS": "0",
                "_save": "Save",
            },
        )

    def test_missing_tampered_and_other_record_revisions_cannot_bypass_stale_detection(self):
        valid = self.revision()
        other = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        other_revision = self.revision(reverse("admin:webcaf_organisation_change", args=[other.pk]))
        for revision in ("", valid + "tampered", other_revision):
            with self.subTest(revision=revision):
                response = self.post(revision)
                self.assertEqual(response.status_code, 200)
                self.assertIn("changed", str(response.context["adminform"].form.non_field_errors()))
                self.council.refresh_from_db()
                self.assertEqual(self.council.name, "Test Council")
                self.assertEqual(self.council.history.count(), 1)
        self.assertEqual(self.post(valid).status_code, 302)
        self.assertNotIn("revision", LogEntry.objects.latest("action_time").change_message.lower())

    def test_domain_only_import_invalidates_open_admin_form_without_losing_links(self):
        revision = self.revision()
        result = import_organisations(
            SimpleUploadedFile("councils.csv", OrganisationAdminImportNameConcurrencyTest.content), user=self.user
        )
        self.assertEqual(result.updated, 1)
        response = self.post(revision)
        self.assertEqual(response.status_code, 200)
        self.assertIn("changed", str(response.context["adminform"].form.non_field_errors()))
        self.assertEqual(self.council.history.count(), 2)
        self.assertEqual(self.council.email_domain_links.count(), 1)

    def test_change_between_object_loading_and_form_creation_does_not_sign_newer_values(self):
        Organisation.objects.filter(pk=self.council.pk).update(name="Latest Council")
        admin = OrganisationAdmin(Organisation, AdminSite())
        form_class = admin.get_form(RequestFactory().get(self.url), self.council)
        revision = form_class(instance=self.council)["revision"].value()
        response = self.post(revision)
        self.assertEqual(response.status_code, 200)
        self.assertIn("changed", str(response.context["adminform"].form.non_field_errors()))
        self.council.refresh_from_db()
        self.assertEqual(self.council.name, "Latest Council")


class OrganisationAdminRemovedFieldsTest(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.admin = OrganisationAdmin(Organisation, AdminSite())

    def test_form_has_no_contact_parent_or_reference_fields(self):
        form_class = self.admin.get_form(self.factory.get("/admin/webcaf/organisation/add/"))
        for field_name in ["contact_name", "contact_email", "contact_role", "parent_organisation", "reference"]:
            with self.subTest(field_name=field_name):
                self.assertNotIn(field_name, form_class.base_fields)

    def test_list_shows_the_organisation_id_instead_of_the_reference(self):
        self.assertIn("id", self.admin.list_display)
        self.assertNotIn("reference", self.admin.list_display)
        self.assertNotIn("reference", self.admin.search_fields)


class OrganisationAdminImportCSVTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(username="admin", email="admin@test.gov.uk")
        self.client.force_login(self.user)
        self.url = reverse("admin:import-org-csv")

    def upload(self, rows=None, headers=CSV_HEADERS):
        buffer = StringIO()
        writer = csv.DictWriter(buffer, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows if rows is not None else [self.row()])
        return SimpleUploadedFile("councils.csv", buffer.getvalue().encode(), content_type="text/csv")

    @staticmethod
    def row(**overrides):
        return {"Organisation": "Test Council", "GSS code": "E06000001", "Type": "Council", **overrides}

    @staticmethod
    def legacy_council(name="Test Council"):
        organisation = Organisation(name=name, organisation_type="council")
        # Existing legacy data can lack a code, although new Admin/model saves cannot.
        Organisation.objects.bulk_create([organisation])
        return organisation

    def test_upload_page_and_download_use_the_same_four_column_schema(self):
        self.assertEqual(CSV_HEADERS, ("Organisation", "GSS code", "Type", "Domains"))
        response = self.client.get(self.url)
        self.assertContains(response, ", ".join(CSV_HEADERS))
        self.assertContains(response, "managed separately through council onboarding")
        self.assertContains(response, "Only upload approved domains")
        self.assertContains(response, "Dataset approval is an operational check")
        self.assertContains(response, "webcaf.add_allowedemaildomain")
        self.assertContains(response, "webcaf.add_organisationemaildomain")
        self.assertContains(response, "webcaf.change_organisation")
        self.assertContains(
            response, "Type must be Council, including for combined authorities and the Greater London Authority."
        )
        self.assertContains(response, "Preview only")
        response = self.client.get(reverse("admin:import-org-csv-template"))
        self.assertEqual(list(csv.reader(StringIO(response.content.decode()))), [list(CSV_HEADERS)])

    def test_success_renders_counts_subtypes_and_only_absent_councils(self):
        missing = Organisation.objects.create(name="Missing Council", organisation_type="council", gss_code="E06000002")
        Organisation.objects.create(name="Not a Council", organisation_type="mhclg")
        response = self.client.post(self.url, {"action": "import", "csv_file": self.upload()})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "1 created, 0 updated, 0 unchanged")
        self.assertContains(response, "Organisation created.")
        self.assertContains(response, "Unitary authority")
        self.assertContains(response, "Existing councils not in this file")
        self.assertContains(response, missing.name)
        self.assertNotContains(response, "Not a Council")
        organisation = Organisation.objects.get(gss_code="E06000001")
        self.assertEqual(organisation.history.first().history_user, self.user)
        self.assertEqual(organisation.history.first().history_change_reason, "Council CSV import, row 2")

    def test_combined_authority_is_displayed_as_derived_subtype(self):
        response = self.client.post(
            self.url, {"action": "import", "csv_file": self.upload([self.row(**{"GSS code": "E47000001"})])}
        )
        self.assertContains(response, "Combined authority")
        self.assertEqual(Organisation.objects.get().organisation_type, "council")

    def test_gla_is_imported_as_council_with_derived_subtype(self):
        rows = [self.row(**{"Organisation": "Greater London Authority", "GSS code": "E61000001"})]
        response = self.client.post(self.url, {"action": "import", "csv_file": self.upload(rows)})
        self.assertContains(response, "1 created, 0 updated, 0 unchanged")
        self.assertEqual(response.context["import_result"].changes[0].council_subtype, "Greater London Authority")
        self.assertEqual(Organisation.objects.get().organisation_type, "council")

    def test_preview_and_missing_action_report_proposals_without_saves(self):
        rows = [
            self.row(**{"Organisation": "Greater London Authority", "GSS code": "E61000001", "Domains": "new.gov.uk"})
        ]
        for action in [{"action": "preview"}, {}]:
            with self.subTest(action=action):
                before = OrganisationImportPermissionTest.snapshot()
                with self.assertLogs("OrganisationAdmin", level="INFO") as captured:
                    response = self.client.post(self.url, {**action, "csv_file": self.upload(rows)})
                self.assertContains(response, "Preview only — nothing saved")
                self.assertContains(response, "1 would be created, 0 would be updated, 0 unchanged")
                self.assertContains(response, "Organisation would be created.")
                self.assertContains(response, "Would create")
                self.assertNotContains(response, "/None/change/")
                self.assertIsNone(response.context["import_result"].changes[0].pk)
                self.assertEqual(OrganisationImportPermissionTest.snapshot(), before)
                self.assertIn("preview completed", " ".join(captured.output))
                self.assertNotIn("import completed", " ".join(captured.output))

    def test_preview_links_existing_councils_without_updating_them(self):
        council = Organisation.objects.create(name="Old Council", organisation_type="council", gss_code="E06000001")
        before = OrganisationImportPermissionTest.snapshot()
        response = self.client.post(self.url, {"action": "preview", "csv_file": self.upload()})
        self.assertContains(response, "0 would be created, 1 would be updated, 0 unchanged")
        self.assertContains(response, reverse("admin:webcaf_organisation_change", args=[council.pk]))
        self.assertEqual(OrganisationImportPermissionTest.snapshot(), before)

    def test_unknown_action_is_rejected_without_importing(self):
        response = self.client.post(self.url, {"action": "unexpected", "csv_file": self.upload()})
        self.assertContains(response, "Choose Preview only or Validate and import.")
        self.assertFalse(Organisation.objects.exists())

    def test_preview_rejects_london_regional_code_without_writes(self):
        response = self.client.post(
            self.url, {"action": "preview", "csv_file": self.upload([self.row(**{"GSS code": "E12000007"})])}
        )
        self.assertContains(response, "E12000007 is not the GSS code")
        self.assertContains(response, "Nothing was saved")
        self.assertFalse(Organisation.objects.exists())

    def test_missing_upload_is_reported(self):
        self.assertContains(self.client.post(self.url), "Choose a CSV file to upload.")
        self.assertFalse(Organisation.objects.exists())

    def test_all_row_errors_are_rendered_without_partial_writes(self):
        rows = [self.row(), self.row(**{"Organisation": "Invalid Council", "GSS code": "bad", "Domains": "bad_domain"})]
        response = self.client.post(self.url, {"action": "import", "csv_file": self.upload(rows)})
        self.assertContains(response, "Row 3")
        self.assertContains(response, "Enter a valid GSS code")
        self.assertContains(response, "Enter a valid domain name")
        self.assertContains(response, "Nothing was saved")
        self.assertFalse(Organisation.objects.exists())

    def test_other_organisation_type_cannot_be_reclassified_by_gss_match(self):
        existing = Organisation.objects.create(name="MHCLG", organisation_type="mhclg", gss_code="E06000001")
        response = self.client.post(
            self.url, {"action": "import", "csv_file": self.upload([self.row(Domains="new.gov.uk")])}
        )
        self.assertContains(response, "Only existing Council records can be updated")
        existing.refresh_from_db()
        self.assertEqual(existing.organisation_type, "mhclg")
        self.assertEqual(existing.name, "MHCLG")
        self.assertFalse(AllowedEmailDomain.objects.exists())

    def test_reconciliation_candidates_link_to_admin_for_manual_review(self):
        existing = self.legacy_council()
        response = self.client.post(self.url, {"action": "import", "csv_file": self.upload()})
        self.assertContains(response, "Potential existing Council record without a GSS code")
        self.assertContains(response, reverse("admin:webcaf_organisation_change", args=[existing.pk]))
        existing.refresh_from_db()
        self.assertIsNone(existing.gss_code)
        self.assertEqual(Organisation.objects.count(), 1)

    def test_admin_reconciliation_is_audited_and_following_import_uses_same_record(self):
        existing = self.legacy_council()
        url = reverse("admin:webcaf_organisation_change", args=[existing.pk])
        revision = self.client.get(url).context["adminform"].form["revision"].value()
        response = self.client.post(
            url,
            {
                "revision": revision,
                "name": existing.name,
                "organisation_type": "council",
                "gss_code": "E06000001",
                "email_domain_links-TOTAL_FORMS": "0",
                "email_domain_links-INITIAL_FORMS": "0",
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        history = existing.history.first()
        self.assertEqual(history.history_user, self.user)
        self.assertEqual(history.gss_code, "E06000001")
        response = self.client.post(self.url, {"action": "import", "csv_file": self.upload()})
        self.assertContains(response, "0 created, 0 updated, 1 unchanged")
        self.assertEqual(Organisation.objects.get(gss_code="E06000001").pk, existing.pk)

    def test_import_does_not_create_or_change_users_profiles_memberships_or_roles(self):
        organisation = Organisation.objects.create(
            name="Test Council", gss_code="E06000001", organisation_type="council"
        )
        member = User.objects.create_user(username="existing", email="existing@test.gov.uk")
        UserProfile.objects.create(user=member, organisation=organisation, role="cyber_advisor")
        users_before = list(User.objects.values().order_by("pk"))
        profiles_before = list(UserProfile.objects.values().order_by("pk"))
        response = self.client.post(
            self.url,
            {
                "csv_file": self.upload(
                    [
                        self.row(),
                        self.row(**{"Organisation": "New Council", "GSS code": "E06000002", "Domains": "new.gov.uk"}),
                    ]
                ),
                "action": "import",
            },
        )
        self.assertContains(response, "1 created, 0 updated, 1 unchanged")
        self.assertEqual(list(User.objects.values().order_by("pk")), users_before)
        self.assertEqual(list(UserProfile.objects.values().order_by("pk")), profiles_before)

    def test_false_positive_shared_domain_is_resolved_by_audited_manual_creation(self):
        domain = AllowedEmailDomain.objects.create(domain="shared.gov.uk")
        legacy = self.legacy_council("Unrelated Legacy Council")
        OrganisationEmailDomain.objects.create(organisation=legacy, domain=domain)
        rows = [self.row(Domains=domain.domain)]
        response = self.client.post(self.url, {"action": "import", "csv_file": self.upload(rows)})
        self.assertContains(response, "Potential existing Council record without a GSS code")
        response = self.client.post(
            reverse("admin:webcaf_organisation_add"),
            {
                "name": "Test Council",
                "gss_code": "E06000001",
                "organisation_type": "council",
                "email_domain_links-TOTAL_FORMS": "0",
                "email_domain_links-INITIAL_FORMS": "0",
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        council = Organisation.objects.get(gss_code="E06000001")
        self.assertEqual(council.history.first().history_user, self.user)
        response = self.client.post(self.url, {"action": "import", "csv_file": self.upload(rows)})
        self.assertContains(response, "0 created, 1 updated, 0 unchanged")
        legacy.refresh_from_db()
        self.assertIsNone(legacy.gss_code)
        self.assertEqual(Organisation.objects.count(), 2)
        self.assertEqual(OrganisationEmailDomain.objects.count(), 2)

    def test_every_removed_or_legacy_column_is_rejected_without_creating_records(self):
        for header in UNSUPPORTED_HEADERS:
            with self.subTest(header=header):
                response = self.client.post(
                    self.url,
                    {
                        "csv_file": self.upload(
                            [self.row(**{header: "legacy@test.gov.uk"})], headers=(*CSV_HEADERS, header)
                        ),
                        "action": "import",
                    },
                )
                self.assertContains(response, f"Unsupported columns: {header}.")
                self.assertContains(response, "Expected CSV schema")
                self.assertFalse(Organisation.objects.exists())
                self.assertFalse(AllowedEmailDomain.objects.exists())
                self.assertEqual(User.objects.count(), 1)
                self.assertFalse(UserProfile.objects.exists())

    def test_new_domain_and_link_history_record_the_importing_user(self):
        response = self.client.post(
            self.url, {"action": "import", "csv_file": self.upload([self.row(Domains="new.gov.uk")])}
        )
        self.assertContains(response, "1 created")
        for model in (AllowedEmailDomain, OrganisationEmailDomain):
            self.assertEqual(model.history.first().history_user, self.user)
            self.assertEqual(model.history.first().history_change_reason, "Council CSV import, row 2")

    def test_import_logs_never_include_emails_or_database_error_details(self):
        email = "private.person@test.gov.uk"
        with self.assertLogs("OrganisationAdmin", level="INFO") as captured:
            self.client.post(
                self.url, {"action": "import", "csv_file": self.upload([self.row(**{"Organisation": email})])}
            )
        self.assertNotIn(email, " ".join(captured.output))
        with patch.object(Organisation, "save", side_effect=IntegrityError(f"Failing row contains {email}")):
            with self.assertLogs("OrganisationAdmin", level="WARNING") as captured:
                response = self.client.post(self.url, {"action": "import", "csv_file": self.upload([self.row()])})
        self.assertContains(response, "Nothing was saved")
        self.assertNotContains(response, email)
        self.assertNotIn(email, " ".join(captured.output))

    def test_rejected_contact_email_column_is_not_logged(self):
        email = "private.person@test.gov.uk"
        with self.assertLogs("OrganisationAdmin", level="WARNING") as captured:
            response = self.client.post(
                self.url,
                {
                    "csv_file": self.upload(
                        [self.row(**{"Contact email": email})], headers=(*CSV_HEADERS, "Contact email")
                    ),
                    "action": "import",
                },
            )
        self.assertContains(response, "Nothing was saved")
        self.assertNotIn(email, " ".join(captured.output))


class OrganisationImportPermissionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="staff", is_staff=True)
        self.client.force_login(self.user)
        self.upload_url = reverse("admin:import-org-csv")
        self.template_url = reverse("admin:import-org-csv-template")

    def grant(self, *codenames):
        self.user.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="webcaf", codename__in=codenames)
        )
        self.user = User.objects.get(pk=self.user.pk)

    @staticmethod
    def row(**overrides):
        return {"Organisation": "Test Council", "GSS code": "E06000001", "Type": "Council", **overrides}

    def post_rows(self, rows):
        buffer = StringIO()
        writer = csv.DictWriter(buffer, fieldnames=CSV_HEADERS)
        writer.writeheader()
        writer.writerows(rows)
        return self.client.post(
            self.upload_url,
            {
                "action": "import",
                "csv_file": SimpleUploadedFile("councils.csv", buffer.getvalue().encode(), content_type="text/csv"),
            },
        )

    @staticmethod
    def snapshot():
        models = (
            Organisation,
            Organisation.history.model,
            AllowedEmailDomain,
            AllowedEmailDomain.history.model,
            OrganisationEmailDomain,
            OrganisationEmailDomain.history.model,
        )
        return [list(model.objects.order_by(model._meta.pk.name).values()) for model in models]

    def assert_permission_rejection(self, response, *codenames):
        self.assertContains(response, "Nothing was saved")
        self.assertIsNone(response.context["import_result"])
        issues = response.context["import_issues"]
        self.assertEqual(len(issues), len(codenames))
        for codename in codenames:
            self.assertTrue(
                any(issue.field == "Permissions" and f"webcaf.{codename}" in issue.message for issue in issues)
            )

    def test_staff_without_add_permission_cannot_open_upload_download_or_execute_import(self):
        for url, method in ((self.upload_url, "get"), (self.upload_url, "post"), (self.template_url, "get")):
            with self.subTest(url=url, method=method):
                self.assertEqual(getattr(self.client, method)(url).status_code, 403)
        self.assertFalse(Organisation.objects.exists())

    def test_add_permission_allows_page_template_and_councils_without_domain_writes(self):
        self.grant("add_organisation")
        self.assertEqual(self.client.get(self.upload_url).status_code, 200)
        self.assertEqual(self.client.get(self.template_url).status_code, 200)
        response = self.post_rows([self.row()])
        self.assertContains(response, "1 created, 0 updated, 0 unchanged")
        self.assertEqual(Organisation.history.first().history_user, self.user)
        self.assertFalse(AllowedEmailDomain.objects.exists())

    def test_organisation_add_alone_cannot_create_domains_or_links_and_nothing_is_saved(self):
        self.grant("add_organisation")
        before = self.snapshot()
        with (
            patch.object(Organisation, "save") as organisation_save,
            patch.object(AllowedEmailDomain, "save") as domain_save,
            patch.object(OrganisationEmailDomain, "save") as link_save,
        ):
            response = self.post_rows(
                [
                    self.row(**{"Organisation": "Another Council", "GSS code": "E06000002"}),
                    self.row(Domains="new.gov.uk"),
                ]
            )
        self.assert_permission_rejection(response, "add_allowedemaildomain", "add_organisationemaildomain")
        self.assertEqual({issue.row_number for issue in response.context["import_issues"]}, {3})
        for save in (organisation_save, domain_save, link_save):
            save.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_new_domains_require_domain_add_permission_even_with_link_permission(self):
        self.grant("add_organisation", "add_organisationemaildomain")
        before = self.snapshot()
        response = self.post_rows([self.row(Domains="new.gov.uk")])
        self.assert_permission_rejection(response, "add_allowedemaildomain")
        self.assertEqual(self.snapshot(), before)

    def test_new_links_require_link_add_permission_even_with_domain_permission(self):
        self.grant("add_organisation", "add_allowedemaildomain")
        before = self.snapshot()
        response = self.post_rows([self.row(Domains="new.gov.uk")])
        self.assert_permission_rejection(response, "add_organisationemaildomain")
        self.assertEqual(self.snapshot(), before)

    def test_new_councils_and_domains_need_add_permissions_but_not_organisation_change(self):
        self.grant("add_organisation", "add_allowedemaildomain", "add_organisationemaildomain")
        response = self.post_rows([self.row(Domains="new.gov.uk")])
        self.assertContains(response, "1 created, 0 updated, 0 unchanged")
        self.assertFalse(self.user.has_perm("webcaf.change_organisation"))
        self.assertEqual(AllowedEmailDomain.objects.count(), 1)
        self.assertEqual(OrganisationEmailDomain.objects.count(), 1)

    def test_existing_council_updates_require_change_permission_and_reject_the_whole_file(self):
        self.grant("add_organisation", "add_allowedemaildomain", "add_organisationemaildomain")
        Organisation.objects.create(name="Old Council", gss_code="E06000001", organisation_type="council")
        before = self.snapshot()
        response = self.post_rows(
            [
                self.row(**{"Organisation": "Another Council", "GSS code": "E06000002", "Domains": "new.gov.uk"}),
                self.row(),
            ]
        )
        self.assert_permission_rejection(response, "change_organisation")
        self.assertEqual(response.context["import_issues"][0].row_number, 3)
        self.assertEqual(self.snapshot(), before)

    def test_domain_only_updates_to_existing_councils_also_require_change_permission(self):
        self.grant("add_organisation", "add_organisationemaildomain")
        Organisation.objects.create(name="Test Council", gss_code="E06000001", organisation_type="council")
        domain = AllowedEmailDomain.objects.create(domain="existing.gov.uk")
        before = self.snapshot()
        response = self.post_rows([self.row(Domains=domain.domain)])
        self.assert_permission_rejection(response, "change_organisation")
        self.assertEqual(self.snapshot(), before)

    def test_reusing_a_domain_requires_link_add_but_not_domain_add_or_change_permissions(self):
        self.grant("add_organisation", "change_organisation", "add_organisationemaildomain")
        council = Organisation.objects.create(name="Test Council", gss_code="E06000001", organisation_type="council")
        domain = AllowedEmailDomain.objects.create(domain="existing.gov.uk")
        domain_history = list(domain.history.values())
        response = self.post_rows([self.row(Domains=domain.domain)])
        self.assertContains(response, "0 created, 1 updated, 0 unchanged")
        link = OrganisationEmailDomain.objects.get(organisation=council, domain=domain)
        self.assertEqual(link.history.first().history_user, self.user)
        self.assertEqual(list(domain.history.values()), domain_history)
        for permission in ("add_allowedemaildomain", "change_allowedemaildomain", "change_organisationemaildomain"):
            self.assertFalse(self.user.has_perm(f"webcaf.{permission}"))

    def test_unchanged_councils_and_links_need_no_extra_write_permissions_or_history(self):
        self.grant("add_organisation")
        council = Organisation.objects.create(name="Test Council", gss_code="E06000001", organisation_type="council")
        domain = AllowedEmailDomain.objects.create(domain="existing.gov.uk")
        OrganisationEmailDomain.objects.create(organisation=council, domain=domain)
        before = self.snapshot()
        response = self.post_rows([self.row(Domains=domain.domain)])
        self.assertContains(response, "0 created, 0 updated, 1 unchanged")
        self.assertEqual(self.snapshot(), before)

    def test_renames_without_domain_writes_need_no_domain_permissions(self):
        self.grant("add_organisation", "change_organisation")
        council = Organisation.objects.create(name="Old Council", gss_code="E06000001", organisation_type="council")
        domain = AllowedEmailDomain.objects.create(domain="existing.gov.uk")
        OrganisationEmailDomain.objects.create(organisation=council, domain=domain, is_primary=True)
        link_history = list(OrganisationEmailDomain.history.values())
        response = self.post_rows([self.row()])
        self.assertContains(response, "0 created, 1 updated, 0 unchanged")
        council.refresh_from_db()
        self.assertEqual(council.name, "Test Council")
        self.assertEqual(list(OrganisationEmailDomain.history.values()), link_history)

    def test_permitted_non_superuser_imports_mixed_rows_with_domain_and_link_audit_details(self):
        self.grant("add_organisation", "change_organisation", "add_allowedemaildomain", "add_organisationemaildomain")
        existing = Organisation.objects.create(name="Old Council", gss_code="E06000001", organisation_type="council")
        unchanged = Organisation.objects.create(
            name="Unchanged Council", gss_code="E06000003", organisation_type="council"
        )
        response = self.post_rows(
            [
                self.row(**{"Organisation": "New Council", "GSS code": "E06000002", "Domains": "shared.gov.uk"}),
                self.row(Domains="shared.gov.uk"),
                self.row(**{"Organisation": unchanged.name, "GSS code": unchanged.gss_code}),
            ]
        )
        self.assertContains(response, "1 created, 1 updated, 1 unchanged")
        self.assertFalse(self.user.is_superuser)
        domain = AllowedEmailDomain.objects.get(domain="shared.gov.uk")
        created = Organisation.objects.get(gss_code="E06000002")
        self.assertEqual(domain.history.count(), 1)
        self.assertEqual(domain.history.first().history_user, self.user)
        self.assertEqual(domain.history.first().history_change_reason, "Council CSV import, row 2")
        self.assertEqual(
            set(
                OrganisationEmailDomain.history.values_list(
                    "organisation_id", "domain_id", "history_user_id", "history_change_reason"
                )
            ),
            {
                (created.pk, domain.pk, self.user.pk, "Council CSV import, row 2"),
                (existing.pk, domain.pk, self.user.pk, "Council CSV import, row 3"),
            },
        )
        self.assertEqual(existing.history.first().history_user, self.user)
        self.assertEqual(unchanged.history.count(), 1)

    def test_import_link_is_hidden_without_add_permission(self):
        self.grant("view_organisation")
        response = self.client.get(reverse("admin:webcaf_organisation_changelist"))
        self.assertNotContains(response, 'href="import-org-csv/"')
        self.grant("add_organisation")
        response = self.client.get(reverse("admin:webcaf_organisation_changelist"))
        self.assertContains(response, 'href="import-org-csv/"')

    def test_nonstaff_and_inactive_users_with_add_permission_are_refused(self):
        self.grant("add_organisation")
        for flags in ({"is_staff": False}, {"is_staff": True, "is_active": False}):
            User.objects.filter(pk=self.user.pk).update(**flags)
            self.user.refresh_from_db()
            self.client.force_login(self.user)
            for url in (self.upload_url, self.template_url):
                self.assertEqual(self.client.get(url).status_code, 302)
            self.assertEqual(self.client.post(self.upload_url).status_code, 302)
        self.assertFalse(Organisation.objects.exists())


class OrganisationAdminImportNameConcurrencyTest(TransactionTestCase):
    content = b"Organisation,GSS code,Type,Domains\nTest Council,E06000001,Council,new.gov.uk\n"

    def setUp(self):
        self.user = User.objects.create_superuser(username="admin", email="admin@test.gov.uk")

    def run_import(self, lock_attempted=None):
        def track_lock(execute, sql, params, many, context):
            if lock_attempted is not None and "pg_advisory_xact_lock" in sql and len(params) == 1:
                lock_attempted.set()
            return execute(sql, params, many, context)

        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            with connection.execute_wrapper(track_lock):
                return import_organisations(SimpleUploadedFile("councils.csv", self.content), user=self.user)
        finally:
            connections.close_all()

    def run_admin_post(
        self,
        organisation=None,
        name="test  COUNCIL",
        lock_attempted=None,
        history_id=None,
        code=None,
        row_attempted=None,
    ):
        def track_lock(execute, sql, params, many, context):
            if lock_attempted is not None and "pg_advisory_xact_lock" in sql and len(params) == 1:
                lock_attempted.set()
            if row_attempted is not None and 'FROM "webcaf_organisation"' in sql and "FOR UPDATE" in sql:
                row_attempted.set()
            return execute(sql, params, many, context)

        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            client = Client()
            client.force_login(self.user)
            if history_id is not None:
                url = reverse("admin:webcaf_organisation_simple_history", args=[organisation.pk, history_id])
            elif organisation is not None:
                url = reverse("admin:webcaf_organisation_change", args=[organisation.pk])
            else:
                url = reverse("admin:webcaf_organisation_add")
            form = client.get(url).context["adminform"].form
            revision = {"revision": form["revision"].value()} if organisation is not None else {}
            with connection.execute_wrapper(track_lock):
                return client.post(
                    url,
                    {
                        "name": name,
                        "organisation_type": "council",
                        "gss_code": code
                        if code is not None
                        else (organisation.gss_code if organisation is not None else "E06000002"),
                        **revision,
                        "email_domain_links-TOTAL_FORMS": "0",
                        "email_domain_links-INITIAL_FORMS": "0",
                        "_save": "Save",
                    },
                )
        finally:
            connections.close_all()

    def assert_import_wins(self, organisation=None, history_id=None):
        planned, continue_import, admin_lock_attempted = Event(), Event(), Event()
        original_plan_rows = organisation_importer._plan_rows

        def pause_after_validation(*args, **kwargs):
            result = original_plan_rows(*args, **kwargs)
            planned.set()
            if not continue_import.wait(timeout=15):
                raise AssertionError("The paused import was not released.")
            return result

        with patch.object(organisation_importer, "_plan_rows", new=pause_after_validation):
            with ThreadPoolExecutor(max_workers=2) as executor:
                imported = executor.submit(self.run_import)
                try:
                    self.assertTrue(planned.wait(timeout=5))
                    admin_post = executor.submit(
                        self.run_admin_post, organisation, "test  COUNCIL", admin_lock_attempted, history_id
                    )
                    self.assertTrue(admin_lock_attempted.wait(timeout=5))
                    self.assertFalse(admin_post.done())
                finally:
                    continue_import.set()
                self.assertEqual(imported.result(timeout=20).created, 1)
                response = admin_post.result(timeout=20)
        self.assertEqual(response.status_code, 200)
        self.assertIn("ignoring case and whitespace", response.context["adminform"].form.errors["name"][0])
        self.assertEqual(Organisation.objects.filter(name="Test Council").count(), 1)
        if organisation is None:
            self.assertEqual(Organisation.objects.count(), 1)
        else:
            organisation.refresh_from_db()
            self.assertEqual(organisation.name, "Other Council")

    def assert_admin_wins(self, organisation=None):
        validated, continue_admin, import_lock_attempted = Event(), Event(), Event()
        original_save_model = OrganisationAdmin.save_model

        def pause_before_admin_save(admin, *args, **kwargs):
            validated.set()
            if not continue_admin.wait(timeout=15):
                raise AssertionError("The paused Admin save was not released.")
            return original_save_model(admin, *args, **kwargs)

        with patch.object(OrganisationAdmin, "save_model", new=pause_before_admin_save):
            with ThreadPoolExecutor(max_workers=2) as executor:
                admin_post = executor.submit(self.run_admin_post, organisation)
                try:
                    self.assertTrue(validated.wait(timeout=5))
                    imported = executor.submit(self.run_import, import_lock_attempted)
                    self.assertTrue(import_lock_attempted.wait(timeout=5))
                    self.assertFalse(imported.done())
                finally:
                    continue_admin.set()
                self.assertEqual(admin_post.result(timeout=20).status_code, 302)
                with self.assertRaises(OrganisationImportError) as caught:
                    imported.result(timeout=20)
        self.assertTrue(any("name" in issue.message.lower() for issue in caught.exception.issues))
        self.assertFalse(Organisation.objects.filter(gss_code="E06000001").exists())
        self.assertFalse(AllowedEmailDomain.objects.exists())
        self.assertFalse(OrganisationEmailDomain.objects.exists())
        self.assertEqual(Organisation.objects.count(), 1)

    def test_admin_create_waits_for_import_then_rejects_conflicting_name(self):
        self.assert_import_wins()

    def assert_same_record_edit_is_rejected(self, *, changed_code=False, restore=False):
        council = Organisation.objects.create(name="Old Council", organisation_type="council", gss_code="E06000001")
        history_id = council.history.first().history_id if restore else None
        planned, release, attempted = Event(), Event(), Event()
        original = organisation_importer._plan_rows

        def pause(*args, **kwargs):
            result = original(*args, **kwargs)
            planned.set()
            if not release.wait(timeout=15):
                raise AssertionError("Import not released")
            return result

        with patch.object(organisation_importer, "_plan_rows", new=pause):
            with ThreadPoolExecutor(max_workers=2) as executor:
                imported = executor.submit(self.run_import)
                try:
                    self.assertTrue(planned.wait(timeout=5))
                    posted = executor.submit(
                        self.run_admin_post,
                        council,
                        "Admin Rename",
                        None if changed_code else attempted,
                        history_id,
                        "E06000002" if changed_code else None,
                        attempted if changed_code else None,
                    )
                    self.assertTrue(attempted.wait(timeout=5))
                finally:
                    release.set()
                self.assertEqual(imported.result(timeout=20).updated, 1)
                response = posted.result(timeout=20)
        self.assertEqual(response.status_code, 200)
        self.assertIn("changed", str(response.context["adminform"].form.non_field_errors()))
        council.refresh_from_db()
        self.assertEqual(council.name, "Test Council")
        self.assertEqual(council.history.count(), 2)

    def test_same_record_admin_rename_cannot_overwrite_import_after_identity_lock_wait(self):
        self.assert_same_record_edit_is_rejected()

    def test_same_record_admin_edit_of_both_name_and_code_is_rejected_after_row_lock_wait(self):
        self.assert_same_record_edit_is_rejected(changed_code=True)

    def test_same_record_history_restore_is_rejected_after_row_lock_wait(self):
        self.assert_same_record_edit_is_rejected(changed_code=True, restore=True)

    def test_stale_browser_submission_and_history_restore_are_rejected(self):
        council = Organisation.objects.create(name="Old Council", organisation_type="council", gss_code="E06000001")
        history_id = council.history.first().history_id
        client = Client()
        client.force_login(self.user)
        for url in (
            reverse("admin:webcaf_organisation_change", args=[council.pk]),
            reverse("admin:webcaf_organisation_simple_history", args=[council.pk, history_id]),
        ):
            with self.subTest(url=url):
                form = client.get(url).context["adminform"].form
                revision = {"revision": form["revision"].value()} if "revision" in form.fields else {}
                council.name = "Latest Council"
                council.save()
                before = council.history.count()
                response = client.post(
                    url,
                    {
                        "name": "Old Council",
                        "gss_code": council.gss_code,
                        "organisation_type": "council",
                        "email_domain_links-TOTAL_FORMS": "0",
                        "email_domain_links-INITIAL_FORMS": "0",
                        "_save": "Save",
                        **revision,
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn("changed", str(response.context["adminform"].form.non_field_errors()))
                council.refresh_from_db()
                self.assertEqual(council.name, "Latest Council")
                self.assertEqual(council.history.count(), before)

    def test_gss_assignment_cannot_enter_import_state_after_row_lock_discovery(self):
        council = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        discovered, release = Event(), Event()

        def pause_after_row_locks(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if 'FROM "webcaf_organisation"' in sql and "FOR UPDATE" in sql:
                discovered.set()
                if not release.wait(timeout=15):
                    raise AssertionError("Import not released")
            return result

        def import_with_pause():
            with connection.execute_wrapper(pause_after_row_locks):
                return self.run_import()

        with ThreadPoolExecutor(max_workers=2) as executor:
            imported = executor.submit(import_with_pause)
            try:
                self.assertTrue(discovered.wait(timeout=5))
                posted = executor.submit(self.run_admin_post, council, "Admin Rename", None, None, "E06000001")
                with self.assertRaises(TimeoutError):
                    posted.result(timeout=1)
            finally:
                release.set()
            self.assertEqual(imported.result(timeout=20).created, 1)
            response = posted.result(timeout=20)
        self.assertEqual(response.status_code, 200)
        self.assertIn("gss_code", response.context["adminform"].form.errors)
        council.refresh_from_db()
        self.assertEqual(council.gss_code, "E06000002")

    def test_import_waits_for_admin_gss_assignment_then_locks_and_updates_that_record(self):
        council = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        validated, release, attempted = Event(), Event(), Event()
        original = OrganisationAdmin.save_model

        def pause(admin, *args, **kwargs):
            validated.set()
            if not release.wait(timeout=15):
                raise AssertionError("Admin not released")
            return original(admin, *args, **kwargs)

        with patch.object(OrganisationAdmin, "save_model", new=pause):
            with ThreadPoolExecutor(max_workers=2) as executor:
                posted = executor.submit(self.run_admin_post, council, "Admin Rename", None, None, "E06000001")
                try:
                    self.assertTrue(validated.wait(timeout=5))
                    imported = executor.submit(self.run_import, attempted)
                    self.assertTrue(attempted.wait(timeout=5))
                finally:
                    release.set()
                self.assertEqual(posted.result(timeout=20).status_code, 302)
                self.assertEqual(imported.result(timeout=20).updated, 1)
        council.refresh_from_db()
        self.assertEqual(council.name, "Test Council")
        self.assertEqual(council.gss_code, "E06000001")
        self.assertEqual(Organisation.objects.count(), 1)

    def test_admin_rename_waits_for_import_then_rejects_conflicting_name(self):
        council = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        self.assert_import_wins(council)

    def test_import_waits_for_admin_create_then_rejects_conflicting_name(self):
        self.assert_admin_wins()

    def test_import_waits_for_admin_rename_then_rejects_conflicting_name(self):
        council = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        self.assert_admin_wins(council)

    def test_admin_history_restore_waits_for_import_then_rejects_conflicting_name(self):
        council = Organisation.objects.create(name="test  COUNCIL", organisation_type="council", gss_code="E06000002")
        history_id = council.history.first().history_id
        council.name = "Other Council"
        council.save()
        self.assert_import_wins(council, history_id)

    def test_nonconflicting_admin_history_restore_is_saved_and_audited(self):
        council = Organisation.objects.create(
            name="Restored Council", organisation_type="council", gss_code="E06000002"
        )
        history_id = council.history.first().history_id
        council.name = "Other Council"
        council.save()
        response = self.run_admin_post(council, "Restored Council", history_id=history_id)
        self.assertEqual(response.status_code, 302)
        council.refresh_from_db()
        self.assertEqual(council.name, "Restored Council")
        self.assertEqual(council.history.count(), 3)
        self.assertEqual(council.history.first().history_user, self.user)

    def test_unrelated_admin_rename_completes_while_import_holds_name_locks(self):
        council = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        planned, continue_import = Event(), Event()
        original_plan_rows = organisation_importer._plan_rows

        def pause_after_validation(*args, **kwargs):
            result = original_plan_rows(*args, **kwargs)
            planned.set()
            if not continue_import.wait(timeout=15):
                raise AssertionError("The paused import was not released.")
            return result

        with patch.object(organisation_importer, "_plan_rows", new=pause_after_validation):
            with ThreadPoolExecutor(max_workers=2) as executor:
                imported = executor.submit(self.run_import)
                try:
                    self.assertTrue(planned.wait(timeout=5))
                    admin_post = executor.submit(self.run_admin_post, council, "Renamed Other Council")
                    self.assertEqual(admin_post.result(timeout=5).status_code, 302)
                finally:
                    continue_import.set()
                self.assertEqual(imported.result(timeout=20).created, 1)
        council.refresh_from_db()
        self.assertEqual(council.name, "Renamed Other Council")
