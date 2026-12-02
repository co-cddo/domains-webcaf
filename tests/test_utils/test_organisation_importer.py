import csv
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO, StringIO
from threading import Barrier, Event
from unittest.mock import patch

from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from webcaf.webcaf.admin import OrganisationAdmin
from webcaf.webcaf.models import AllowedEmailDomain, Organisation, OrganisationEmailDomain
from webcaf.webcaf.utils import organisation_importer
from webcaf.webcaf.utils.council_codes import COUNCIL_GSS_CODES_PATH
from webcaf.webcaf.utils.organisation_importer import (
    CSV_HEADERS,
    MAX_CSV_BYTES,
    REQUIRED_HEADERS,
    UNSUPPORTED_HEADERS,
    OrganisationImportError,
    import_organisations,
)


def create_importer():
    user = User.objects.create_user(username="importer", is_staff=True)
    user.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="webcaf",
            codename__in=(
                "add_organisation",
                "change_organisation",
                "add_allowedemaildomain",
                "add_organisationemaildomain",
            ),
        )
    )
    return user


class OrganisationImporterTest(TestCase):
    def setUp(self):
        self.user = create_importer()

    @staticmethod
    def row(**overrides):
        return {"Organisation": "Test Council", "GSS code": "E06000001", "Type": "Council", **overrides}

    @staticmethod
    def legacy_council(name):
        organisation = Organisation(name=name, organisation_type="council")
        # Existing legacy data can lack a code, although new Admin/model saves cannot.
        Organisation.objects.bulk_create([organisation])
        return organisation

    def upload(self, rows, headers=CSV_HEADERS):
        buffer = StringIO()
        writer = csv.DictWriter(buffer, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
        return BytesIO(buffer.getvalue().encode())

    def import_rows(self, rows, headers=CSV_HEADERS, *, preview=False):
        return import_organisations(self.upload(rows, headers), user=self.user, preview=preview)

    def errors(self, rows, headers=CSV_HEADERS, *, preview=False):
        with self.assertRaises(OrganisationImportError) as caught:
            self.import_rows(rows, headers, preview=preview)
        return caught.exception.issues

    def snapshot(self):
        models = (
            Organisation,
            Organisation.history.model,
            AllowedEmailDomain,
            AllowedEmailDomain.history.model,
            OrganisationEmailDomain,
            OrganisationEmailDomain.history.model,
        )
        return [list(model.objects.order_by(model._meta.pk.name).values()) for model in models]

    def test_direct_calls_require_active_staff_with_organisation_add_permission(self):
        for is_active, is_staff in ((False, True), (True, False)):
            with self.subTest(is_active=is_active, is_staff=is_staff):
                self.user.is_active, self.user.is_staff = is_active, is_staff
                with patch.object(organisation_importer, "_read_rows") as read_rows:
                    issues = self.errors([self.row()])
                read_rows.assert_not_called()
                self.assertEqual(issues[0].field, "Permissions")
        self.user = User.objects.get(pk=self.user.pk)
        self.user.user_permissions.remove(
            Permission.objects.get(content_type__app_label="webcaf", codename="add_organisation")
        )
        with patch.object(organisation_importer, "_read_rows") as read_rows:
            self.assertIn("webcaf.add_organisation", self.errors([self.row()])[0].message)
        read_rows.assert_not_called()
        self.assertFalse(Organisation.objects.exists())

    def test_direct_calls_cannot_bypass_planned_write_permissions(self):
        Organisation.objects.create(name="Old Council", gss_code="E06000001", organisation_type="council")
        before = self.snapshot()
        rows = [
            self.row(**{"Organisation": "New Council", "GSS code": "E06000002", "Domains": "new.gov.uk"}),
            self.row(),
        ]
        for codename in ("change_organisation", "add_allowedemaildomain", "add_organisationemaildomain"):
            with self.subTest(codename=codename):
                permission = Permission.objects.get(content_type__app_label="webcaf", codename=codename)
                self.user.user_permissions.remove(permission)
                self.user = User.objects.get(pk=self.user.pk)
                issues = self.errors(rows)
                self.assertTrue(
                    any(issue.field == "Permissions" and f"webcaf.{codename}" in issue.message for issue in issues)
                )
                self.assertEqual(self.snapshot(), before)
                self.user.user_permissions.add(permission)
                self.user = User.objects.get(pk=self.user.pk)

    def test_imports_every_supported_subtype_as_council_using_the_model_mapping(self):
        expected = {
            "E06000014": "Unitary authority",
            "E07000110": "Non-metropolitan district",
            "E08000035": "Metropolitan district",
            "E09000033": "London borough",
            "E10000016": "County council",
            "E47000003": "Combined authority",
            "E61000001": "Greater London Authority",
        }
        rows = [self.row(**{"Organisation": f"Council {code}", "GSS code": code}) for code in expected]
        result = self.import_rows(rows)
        self.assertEqual((result.created, result.updated, result.unchanged), (7, 0, 0))
        for change in result.changes:
            with self.subTest(code=change.gss_code):
                council = Organisation.objects.get(gss_code=change.gss_code)
                self.assertEqual(council.organisation_type, "council")
                self.assertEqual(council.council_subtype, expected[change.gss_code])
                self.assertEqual(change.council_subtype, council.council_subtype)

    def test_domains_column_can_be_omitted_and_header_order_does_not_matter(self):
        result = self.import_rows([self.row()], headers=tuple(reversed(REQUIRED_HEADERS)))
        self.assertEqual(result.created, 1)

    def test_same_file_is_unchanged_on_reimport_including_history(self):
        row = self.row(Domains="council.gov.uk")
        self.import_rows([row])
        before = self.snapshot()
        result = self.import_rows([row])
        self.assertEqual((result.created, result.updated, result.unchanged), (0, 0, 1))
        self.assertEqual(self.snapshot(), before)

    def test_gla_matches_by_gss_on_update_and_is_unchanged_on_reimport(self):
        row = self.row(**{"Organisation": "Greater London Authority", "GSS code": "E61000001"})
        self.assertEqual(self.import_rows([row]).created, 1)
        gla = Organisation.objects.get(gss_code="E61000001")
        renamed = {**row, "Organisation": "Renamed GLA"}
        self.assertEqual(self.import_rows([renamed]).updated, 1)
        gla.refresh_from_db()
        self.assertEqual(gla.name, "Renamed GLA")
        self.assertEqual(gla.council_subtype, "Greater London Authority")
        before = self.snapshot()
        self.assertEqual(self.import_rows([renamed]).unchanged, 1)
        self.assertEqual(Organisation.objects.get(gss_code="E61000001").pk, gla.pk)
        self.assertEqual(self.snapshot(), before)

    def test_duplicate_gla_rows_and_cross_type_gla_matches_are_rejected(self):
        row = self.row(**{"Organisation": "Greater London Authority", "GSS code": "E61000001"})
        issues = self.errors([row, {**row, "Organisation": "Another GLA"}])
        self.assertTrue(any("Duplicate gss code" in issue.message for issue in issues))
        self.assertFalse(Organisation.objects.exists())
        Organisation.objects.create(name="Different Body", organisation_type="mhclg", gss_code="E61000001")
        before = self.snapshot()
        issues = self.errors([row])
        self.assertTrue(any("Only existing Council records" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_rename_matches_gss_code_and_preserves_organisation_id(self):
        organisation = Organisation.objects.create(
            name="Old Council", gss_code="E06000001", organisation_type="council"
        )
        result = self.import_rows([self.row()])
        organisation.refresh_from_db()
        self.assertEqual((result.created, result.updated, result.unchanged), (0, 1, 0))
        self.assertEqual(organisation.name, "Test Council")
        self.assertEqual(Organisation.objects.get(gss_code="E06000001").pk, organisation.pk)
        self.assertIn("Name: Old Council → Test Council.", result.changes[0].details)

    def test_blank_domains_preserve_primary_domain_and_retired_links(self):
        self.import_rows([self.row()])
        organisation = Organisation.objects.get()
        primary = OrganisationEmailDomain.objects.create(
            organisation=organisation,
            domain=AllowedEmailDomain.objects.create(domain="primary.gov.uk"),
            is_primary=True,
        )
        retired = OrganisationEmailDomain.objects.create(
            organisation=organisation,
            domain=AllowedEmailDomain.objects.create(domain="retired.gov.uk"),
            status="retired",
        )
        before = self.snapshot()
        for row, headers in ((self.row(Domains="  "), CSV_HEADERS), (self.row(), REQUIRED_HEADERS)):
            with self.subTest(headers=headers):
                result = self.import_rows([row], headers=headers)
                self.assertEqual(result.unchanged, 1)
                self.assertEqual(self.snapshot(), before)
        self.assertEqual(set(organisation.email_domain_links.values_list("pk", flat=True)), {primary.pk, retired.pk})

    def test_new_shared_domains_are_normalised_created_once_and_linked_to_both_councils(self):
        rows = [
            self.row(Domains=" Shared.GOV.UK.;shared.gov.uk "),
            self.row(**{"Organisation": "Other Council", "GSS code": "E06000002", "Domains": "shared.gov.uk"}),
        ]
        result = self.import_rows(rows)
        self.assertEqual(result.created, 2)
        self.assertEqual(list(AllowedEmailDomain.objects.values_list("domain", flat=True)), ["shared.gov.uk"])
        self.assertEqual(AllowedEmailDomain.history.count(), 1)
        self.assertEqual(OrganisationEmailDomain.objects.count(), 2)
        self.assertFalse(OrganisationEmailDomain.objects.filter(is_primary=True).exists())
        self.assertTrue(AllowedEmailDomain.allows_email("person@shared.gov.uk"))
        before = self.snapshot()
        self.assertEqual(self.import_rows(rows).unchanged, 2)
        self.assertEqual(self.snapshot(), before)

    def test_existing_allowed_domains_are_linked_without_duplicate_domain_history(self):
        domain = AllowedEmailDomain.objects.create(domain="existing.gov.uk")
        before = domain.history.count()
        self.import_rows([self.row(Domains=domain.domain)])
        self.assertEqual(OrganisationEmailDomain.objects.get().domain, domain)
        self.assertEqual(domain.history.count(), before)

    def test_internationalised_domains_use_the_same_canonical_form_as_admin(self):
        self.import_rows([self.row(Domains="BÜCHER.gov.uk.;xn--bcher-kva.gov.uk")])
        self.assertEqual(list(AllowedEmailDomain.objects.values_list("domain", flat=True)), ["xn--bcher-kva.gov.uk"])
        self.assertEqual(OrganisationEmailDomain.objects.count(), 1)

    def test_domains_are_additive_and_domain_only_change_counts_as_updated(self):
        self.import_rows([self.row(Domains="first.gov.uk")])
        result = self.import_rows([self.row(Domains="second.gov.uk")])
        self.assertEqual((result.created, result.updated, result.unchanged), (0, 1, 0))
        self.assertEqual(
            set(Organisation.objects.get().allowed_email_domains.values_list("domain", flat=True)),
            {"first.gov.uk", "second.gov.uk"},
        )
        self.assertIn("Email domain linked: second.gov.uk.", result.changes[0].details)

    def test_retired_domain_link_is_not_silently_reactivated(self):
        self.import_rows([self.row()])
        domain = AllowedEmailDomain.objects.create(domain="retired.gov.uk")
        OrganisationEmailDomain.objects.create(organisation=Organisation.objects.get(), domain=domain, status="retired")
        before = self.snapshot()
        issues = self.errors([self.row(Domains=f"new.gov.uk;{domain.domain}")])
        self.assertTrue(any("is retired" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_all_errors_are_reported_before_any_organisation_domain_or_link_saves(self):
        rows = [
            self.row(Domains="new.gov.uk"),
            self.row(
                **{
                    "Organisation": "Invalid",
                    "GSS code": "bad",
                    "Type": "Unknown",
                    "Domains": "bad_domain;https://bad.gov.uk",
                }
            ),
            self.row(**{"Organisation": "", "GSS code": "", "Type": ""}),
        ]
        before = self.snapshot()
        with patch.object(Organisation, "save") as organisation_save:
            with patch.object(AllowedEmailDomain, "save") as domain_save:
                with patch.object(OrganisationEmailDomain, "save") as link_save:
                    issues = self.errors(rows)
        for save in (organisation_save, domain_save, link_save):
            save.assert_not_called()
        row_three = [issue for issue in issues if issue.row_number == 3]
        self.assertTrue(any("valid GSS code" in issue.message for issue in row_three))
        self.assertTrue(any("valid choice" in issue.message for issue in row_three))
        self.assertEqual(sum(issue.field == "Domains" for issue in row_three), 2)
        self.assertGreaterEqual(sum(issue.row_number == 4 for issue in issues), 3)
        self.assertEqual(self.snapshot(), before)

    def test_missing_gss_code_rejects_row(self):
        issues = self.errors([self.row(**{"GSS code": ""})])
        self.assertTrue(any("Councils must have a GSS code" in issue.message for issue in issues))

    def test_non_council_and_removed_type_labels_are_rejected(self):
        for label in ("MHCLG", "Independent assurer", "Combined authority", "Other", "Local authority", ""):
            with self.subTest(label=label):
                issues = self.errors([self.row(Type=label)])
                self.assertTrue(any(issue.field in {"Type", "Organisation type"} for issue in issues))
        self.assertFalse(Organisation.objects.exists())

    def test_rejects_non_official_codes_without_creating_domains(self):
        for code in ("E08000099", "E99000001", "W06000001", "E12000007", "E61000002"):
            with self.subTest(code=code):
                issues = self.errors([self.row(**{"GSS code": code, "Domains": "new.gov.uk"})])
                self.assertTrue(any("not the GSS code" in issue.message for issue in issues))
        self.assertFalse(Organisation.objects.exists())
        self.assertFalse(AllowedEmailDomain.objects.exists())

    def test_duplicate_gss_codes_and_normalised_names_report_every_affected_row(self):
        issues = self.errors(
            [
                self.row(),
                self.row(**{"Organisation": " test   COUNCIL "}),
                self.row(**{"Organisation": "Third Council"}),
            ]
        )
        duplicates = [issue for issue in issues if "Duplicate" in issue.message]
        self.assertEqual({issue.row_number for issue in duplicates}, {2, 3, 4})
        self.assertTrue(any("rows 2, 3, 4" in issue.message for issue in duplicates))
        self.assertTrue(any("Duplicate organisation in rows 2, 3" in issue.message for issue in duplicates))

    def test_invalid_row_prevents_existing_updates_new_councils_and_new_domains(self):
        self.import_rows([self.row()])
        before = self.snapshot()
        self.errors(
            [
                self.row(**{"Organisation": "Renamed Council", "Domains": "new.gov.uk"}),
                self.row(**{"Organisation": "New Council", "GSS code": "E06000002"}),
                self.row(**{"Organisation": "Invalid Council", "GSS code": "bad"}),
            ]
        )
        self.assertEqual(self.snapshot(), before)

    def test_gss_code_owned_by_any_non_council_record_blocks_the_entire_import(self):
        for organisation_type in ("mhclg", "independent-assurer", None):
            with self.subTest(organisation_type=organisation_type):
                existing = Organisation.objects.create(
                    name="Existing Body", organisation_type=organisation_type, gss_code="E06000002"
                )
                before = self.snapshot()
                issues = self.errors(
                    [
                        self.row(Domains="new.gov.uk"),
                        self.row(**{"Organisation": "Attempted Rename", "GSS code": existing.gss_code}),
                    ]
                )
                self.assertTrue(
                    any(issue.row_number == 3 and "Only existing Council records" in issue.message for issue in issues)
                )
                self.assertEqual(self.snapshot(), before)
                existing.delete()

    def test_mid_save_failure_rolls_back_councils_new_domains_links_and_all_history(self):
        self.import_rows([self.row()])
        before = self.snapshot()
        original_save = OrganisationEmailDomain.save

        def fail_second_link(link, *args, **kwargs):
            if link.organisation.gss_code == "E06000002":
                raise IntegrityError("Sensitive database detail")
            return original_save(link, *args, **kwargs)

        with patch.object(OrganisationEmailDomain, "save", new=fail_second_link):
            issues = self.errors(
                [
                    self.row(**{"Organisation": "Renamed Council", "Domains": "shared.gov.uk;first.gov.uk"}),
                    self.row(
                        **{
                            "Organisation": "Second Council",
                            "GSS code": "E06000002",
                            "Domains": "shared.gov.uk;second.gov.uk",
                        }
                    ),
                ]
            )
        self.assertTrue(any("Nothing was saved" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_domain_write_failure_rolls_back_preceding_organisation_write(self):
        before = self.snapshot()
        with patch.object(AllowedEmailDomain, "save", side_effect=IntegrityError("Sensitive detail")):
            issues = self.errors([self.row(Domains="new.gov.uk")])
        self.assertTrue(any("Nothing was saved" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_validation_failure_during_save_is_safe_and_rolls_back(self):
        before = self.snapshot()
        with patch.object(Organisation, "save", side_effect=ValidationError("private.person@test.gov.uk")):
            issues = self.errors([self.row()])
        self.assertNotIn("private.person@test.gov.uk", " ".join(issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_lock_failure_is_safe_and_saves_nothing(self):
        before = self.snapshot()
        with patch.object(
            organisation_importer, "_lock_import_state", side_effect=OperationalError("private.person@test.gov.uk")
        ):
            issues = self.errors([self.row(Domains="new.gov.uk")])
        self.assertTrue(any("Nothing was saved" in issue.message for issue in issues))
        self.assertNotIn("private.person@test.gov.uk", " ".join(issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_debug_sql_logs_cannot_expose_email_addresses_even_in_a_name(self):
        email = "private.person@test.gov.uk"
        with self.settings(DEBUG=True):
            with self.assertLogs("django.db.backends", level="DEBUG") as captured:
                self.import_rows([self.row(**{"Organisation": email})])
        self.assertEqual(Organisation.objects.get().name, email)
        for record in captured.records:
            self.assertNotIn(email, repr(record.__dict__))

    def test_header_errors_name_missing_unexpected_and_unsupported_columns_together(self):
        headers = ("Organisation", "Type", "Organisation ID", *UNSUPPORTED_HEADERS)
        issues = self.errors([{"Organisation": "Test Council", "Type": "Council"}], headers=headers)
        messages = " ".join(issue.message for issue in issues)
        self.assertIn("Missing required columns: GSS code.", messages)
        self.assertIn("Unexpected columns: Organisation ID.", messages)
        self.assertIn(f"Unsupported columns: {', '.join(UNSUPPORTED_HEADERS)}.", messages)
        self.assertIn(f"Expected CSV schema: {', '.join(CSV_HEADERS)}.", messages)

    def test_duplicate_headers_are_rejected(self):
        issues = self.errors([self.row()], headers=(*CSV_HEADERS, "Type"))
        self.assertTrue(any("Duplicate columns: Type" in issue.message for issue in issues))

    def test_empty_files_and_headers_without_data_are_rejected(self):
        for content in (b"", b"Organisation,GSS code,Type\n"):
            with self.subTest(content=content):
                with self.assertRaises(OrganisationImportError):
                    import_organisations(BytesIO(content), user=self.user)

    def test_utf8_bom_and_blank_lines_are_supported(self):
        contents = b"\xef\xbb\xbfOrganisation,GSS code,Type\r\n\r\nTest Council,E06000001,Council\r\n"
        self.assertEqual(import_organisations(BytesIO(contents), user=self.user).created, 1)

    def test_wrong_column_counts_malformed_quoting_encoding_and_oversized_files_are_rejected(self):
        for contents in (
            b"Organisation,GSS code,Type\nCouncil,E06000001,Council,extra\n",
            b"Organisation,GSS code,Type\nCouncil,E06000001\n",
            b'Organisation,GSS code,Type\n"unclosed',
            b"\xff",
            b"a" * (MAX_CSV_BYTES + 1),
        ):
            with self.subTest(start=contents[:50]):
                with self.assertRaises(OrganisationImportError):
                    import_organisations(BytesIO(contents), user=self.user)
        self.assertFalse(Organisation.objects.exists())

    def test_multiline_fields_report_physical_csv_line_numbers(self):
        content = b'Organisation,GSS code,Type\n"First\nCouncil",E06000001,Council\nSecond,bad,Council\n'
        with self.assertRaises(OrganisationImportError) as caught:
            import_organisations(BytesIO(content), user=self.user)
        self.assertTrue(
            any(issue.row_number == 4 and "valid GSS" in issue.message for issue in caught.exception.issues)
        )

    def test_existing_council_without_gss_is_reported_not_automatically_matched(self):
        existing = self.legacy_council("Test Council")
        before = self.snapshot()
        issues = self.errors([self.row()])
        self.assertEqual([candidate.pk for issue in issues for candidate in issue.candidates], [existing.pk])
        self.assertEqual(self.snapshot(), before)

    def test_ambiguous_normalised_name_matches_report_all_council_candidates(self):
        first = self.legacy_council("Test Council")
        second = self.legacy_council("test  council")
        issues = self.errors([self.row()])
        self.assertEqual({candidate.pk for issue in issues for candidate in issue.candidates}, {first.pk, second.pk})

    def test_shared_domains_report_potential_renamed_councils_without_merging(self):
        domain = AllowedEmailDomain.objects.create(domain="shared.gov.uk")
        councils = [self.legacy_council(name) for name in ("Old Council", "Another Council")]
        for council in councils:
            OrganisationEmailDomain.objects.create(organisation=council, domain=domain)
        before = self.snapshot()
        issues = self.errors([self.row(Domains=domain.domain)])
        self.assertEqual(
            {candidate.pk for issue in issues for candidate in issue.candidates}, {org.pk for org in councils}
        )
        self.assertEqual(self.snapshot(), before)

    def test_indexed_reconciliation_combines_reasons_and_preserves_distinct_candidates_in_id_order(self):
        first_domain = AllowedEmailDomain.objects.create(domain="first.gov.uk")
        second_domain = AllowedEmailDomain.objects.create(domain="second.gov.uk")
        domain_match = self.legacy_council("Old Council")
        name_and_domain_match = self.legacy_council("TEST  Council")
        known_council = Organisation.objects.create(
            name="Already Identified Council", organisation_type="council", gss_code="E06000003"
        )
        for organisation in (domain_match, name_and_domain_match, known_council):
            for domain in (first_domain, second_domain):
                OrganisationEmailDomain.objects.create(
                    organisation=organisation, domain=domain, status=OrganisationEmailDomain.Status.RETIRED
                )
        before = self.snapshot()
        issues = self.errors([self.row(Domains="first.gov.uk;second.gov.uk")])
        candidates = next(issue.candidates for issue in issues if issue.field == "Reconciliation")
        self.assertEqual([candidate.pk for candidate in candidates], [domain_match.pk, name_and_domain_match.pk])
        self.assertEqual(candidates[0].reason, "shared email domain (not proof of identity)")
        self.assertEqual(candidates[1].reason, "matching name; shared email domain (not proof of identity)")
        self.assertEqual(self.snapshot(), before)

    def test_indexed_name_conflicts_use_unicode_casefold_and_whitespace_normalisation(self):
        Organisation.objects.create(name="Straße\tCouncil", organisation_type="mhclg")
        before = self.snapshot()
        issues = self.errors([self.row(Organisation="STRASSE   COUNCIL")])
        self.assertTrue(any("ignoring case and whitespace" in issue.message for issue in issues))
        self.assertTrue(any("name belongs to another organisation" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_shared_domains_with_non_council_or_unclassified_records_do_not_block_creation(self):
        domain = AllowedEmailDomain.objects.create(domain="shared.gov.uk")
        for organisation_type in ("mhclg", "independent-assurer", None):
            organisation = Organisation.objects.create(
                name=f"Existing {organisation_type}", organisation_type=organisation_type
            )
            OrganisationEmailDomain.objects.create(organisation=organisation, domain=domain)
        result = self.import_rows([self.row(Domains=domain.domain)])
        self.assertEqual(result.created, 1)
        self.assertEqual(result.missing_organisations, [])
        self.assertEqual(OrganisationEmailDomain.objects.count(), 4)

    def test_name_conflict_with_non_council_is_reported_without_reconciliation_or_reclassification(self):
        Organisation.objects.create(name="TEST  Council", organisation_type="mhclg")
        before = self.snapshot()
        issues = self.errors([self.row()])
        self.assertFalse(any(issue.candidates for issue in issues))
        self.assertTrue(any("name belongs to another organisation" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_conflicting_name_does_not_replace_existing_gss_code(self):
        Organisation.objects.create(name="Test Council", gss_code="E06000002", organisation_type="council")
        before = self.snapshot()
        issues = self.errors([self.row()])
        self.assertTrue(any("different GSS code" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_counts_and_absence_list_include_only_councils_including_combined_and_no_code(self):
        first, second = self.row(), self.row(**{"Organisation": "Second Council", "GSS code": "E06000002"})
        self.import_rows([first, second])
        missing = self.legacy_council("Legacy Council Without Code")
        combined = Organisation.objects.create(
            name="Missing Combined Authority", organisation_type="council", gss_code="E47000001"
        )
        for organisation_type in ("mhclg", "independent-assurer", None):
            Organisation.objects.create(name=f"Absent {organisation_type}", organisation_type=organisation_type)
        result = self.import_rows(
            [
                first,
                {**second, "Organisation": "Renamed Council"},
                self.row(**{"Organisation": "Third Council", "GSS code": "E06000003"}),
            ]
        )
        self.assertEqual((result.created, result.updated, result.unchanged), (1, 1, 1))
        self.assertEqual({organisation.pk for organisation in result.missing_organisations}, {missing.pk, combined.pk})

    def test_rename_cannot_collide_with_a_normalised_legacy_council_name_without_gss(self):
        Organisation.objects.create(name="Old Council", gss_code="E06000001", organisation_type="council")
        self.legacy_council("TEST  Council")
        before = self.snapshot()
        issues = self.errors([self.row()])
        self.assertTrue(any("name belongs to another organisation" in issue.message for issue in issues))
        self.assertEqual(self.snapshot(), before)

    def test_standard_validation_messages_match_the_actual_admin_form(self):
        admin = OrganisationAdmin(Organisation, AdminSite())
        form_class = admin.get_form(RequestFactory().get("/admin/webcaf/organisation/add/"))
        for changes, form_data in (
            ({"GSS code": "bad"}, {"gss_code": "bad"}),
            ({"GSS code": ""}, {"gss_code": ""}),
            ({"GSS code": "E08000099"}, {"gss_code": "E08000099"}),
            ({"GSS code": "E12000007"}, {"gss_code": "E12000007"}),
            ({"GSS code": "E61000002"}, {"gss_code": "E61000002"}),
            ({"Type": ""}, {"organisation_type": ""}),
            ({"Type": "Unknown"}, {"organisation_type": "Unknown"}),
            ({"Organisation": "x" * 256}, {"name": "x" * 256}),
        ):
            with self.subTest(changes=changes):
                form = form_class(
                    data={"name": "Test Council", "gss_code": "E06000001", "organisation_type": "council", **form_data}
                )
                self.assertFalse(form.is_valid())
                messages = [issue.message for issue in self.errors([self.row(**changes)])]
                for errors in form.errors.values():
                    for error in errors:
                        self.assertIn(str(error), messages)

    def test_name_validation_does_not_reload_all_names_for_each_imported_row(self):
        rows = [
            self.row(**{"Organisation": "First Council", "GSS code": "E06000001"}),
            self.row(**{"Organisation": "Second Council", "GSS code": "E06000002"}),
            self.row(**{"Organisation": "Third Council", "GSS code": "E06000003"}),
        ]
        self.import_rows(rows)
        with CaptureQueriesContext(connection) as queries:
            result = self.import_rows(rows)
        self.assertEqual(result.unchanged, 3)
        # Exact-name/GSS uniqueness lookups remain targeted ModelForm checks;
        # only the two discovery/refresh reads may load the whole organisation table.
        full_table_reads = [
            query["sql"]
            for query in queries
            if 'FROM "webcaf_organisation"' in query["sql"]
            and query["sql"].lstrip().startswith("SELECT")
            and (" WHERE " not in query["sql"] or query["sql"].startswith('SELECT "webcaf_organisation"."name"'))
        ]
        self.assertEqual(len(full_table_reads), 2, full_table_reads)

    def test_preview_reports_mixed_changes_without_saves_or_history(self):
        existing = Organisation.objects.create(name="Old Council", organisation_type="council", gss_code="E06000001")
        unchanged = Organisation.objects.create(
            name="Unchanged Council", organisation_type="council", gss_code="E06000002"
        )
        missing = Organisation.objects.create(name="Missing Council", organisation_type="council", gss_code="E06000003")
        Organisation.objects.create(name="Not a Council", organisation_type="mhclg")
        rows = [
            self.row(Domains="new.gov.uk"),
            self.row(**{"Organisation": unchanged.name, "GSS code": unchanged.gss_code}),
            self.row(**{"Organisation": "Greater London Authority", "GSS code": "E61000001", "Domains": "new.gov.uk"}),
        ]
        before = self.snapshot()
        with (
            patch.object(organisation_importer, "_save_plan") as save_plan,
            patch.object(Organisation, "save") as organisation_save,
            patch.object(AllowedEmailDomain, "save") as domain_save,
            patch.object(OrganisationEmailDomain, "save") as link_save,
        ):
            result = self.import_rows(rows, preview=True)
        for save in (save_plan, organisation_save, domain_save, link_save):
            save.assert_not_called()
        self.assertTrue(result.preview)
        self.assertEqual((result.created, result.updated, result.unchanged), (1, 1, 1))
        self.assertEqual([change.action for change in result.changes], ["Would update", "Unchanged", "Would create"])
        self.assertEqual([change.pk for change in result.changes], [existing.pk, unchanged.pk, None])
        self.assertEqual(result.changes[2].council_subtype, "Greater London Authority")
        self.assertEqual(
            result.changes[2].details, ["Organisation would be created.", "Email domain linked: new.gov.uk."]
        )
        self.assertEqual(result.missing_organisations, [missing])
        self.assertEqual(self.snapshot(), before)

    def test_preview_checks_all_codes_and_leaves_the_database_unchanged(self):
        with COUNCIL_GSS_CODES_PATH.open(newline="", encoding="utf-8") as reference:
            # Geography labels need not be unique organisation names (e.g. Lancashire).
            rows = [
                self.row(**{"Organisation": f"{row['name']} {row['gss_code']}", "GSS code": row["gss_code"]})
                for row in csv.DictReader(reference)
            ]
        before = self.snapshot()
        result = self.import_rows(rows, preview=True)
        self.assertTrue(result.preview)
        self.assertEqual((result.created, result.updated, result.unchanged), (333, 0, 0))
        self.assertEqual(len(result.changes), 333)
        self.assertEqual(self.snapshot(), before)

    def test_preview_uses_the_same_permissions_and_validation_as_import(self):
        for rows in (
            [self.row(**{"GSS code": "E12000007"})],
            [self.row(**{"GSS code": "E61000002"})],
            [self.row(), self.row()],
        ):
            with self.subTest(rows=rows):
                before = self.snapshot()
                self.assertEqual(self.errors(rows, preview=True), self.errors(rows))
                self.assertEqual(self.snapshot(), before)
        self.user.user_permissions.clear()
        self.user = User.objects.get(pk=self.user.pk)
        self.assertEqual(self.errors([self.row()], preview=True), self.errors([self.row()]))

    def test_preview_checks_planned_write_permissions(self):
        self.user.user_permissions.remove(
            Permission.objects.get(content_type__app_label="webcaf", codename="add_allowedemaildomain")
        )
        self.user = User.objects.get(pk=self.user.pk)
        before = self.snapshot()
        rows = [self.row(Domains="new.gov.uk")]
        self.assertEqual(self.errors(rows, preview=True), self.errors(rows))
        self.assertIn("webcaf.add_allowedemaildomain", self.errors(rows, preview=True)[0].message)
        self.assertEqual(self.snapshot(), before)

    def test_import_revalidates_after_preview(self):
        row = self.row(**{"Organisation": "Greater London Authority", "GSS code": "E61000001"})
        self.assertEqual(self.import_rows([row], preview=True).created, 1)
        gla = Organisation.objects.create(name=row["Organisation"], organisation_type="council", gss_code="E61000001")
        result = self.import_rows([row])
        self.assertFalse(result.preview)
        self.assertEqual((result.created, result.updated, result.unchanged), (0, 0, 1))
        self.assertEqual(result.changes[0].pk, gla.pk)

    def test_planning_normalises_each_stored_name_once_not_once_per_csv_row(self):
        organisations = [
            Organisation.objects.create(name=f"Stored Council {number}", organisation_type="mhclg")
            for number in range(5)
        ]
        rows = [
            organisation_importer.CouncilRow(2, "First Council", "E06000001", "Council", ()),
            organisation_importer.CouncilRow(3, "Second Council", "E06000002", "Council", ()),
            organisation_importer.CouncilRow(4, "Third Council", "E06000003", "Council", ()),
        ]
        issues = []
        with patch.object(
            organisation_importer,
            "normalise_organisation_name",
            wraps=organisation_importer.normalise_organisation_name,
        ) as normalise:
            organisation_importer._plan_rows(
                rows, organisations, {}, {}, organisation_importer.OrganisationAdminForm, issues
            )
        self.assertFalse(issues)
        for organisation in organisations:
            self.assertEqual(sum(call.args == (organisation.name,) for call in normalise.call_args_list), 1)


class OrganisationImporterConcurrencyTest(TransactionTestCase):
    @staticmethod
    def run_import_in_thread(contents, user):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
            return import_organisations(BytesIO(contents), user=user)
        finally:
            connections.close_all()

    def import_simultaneously(self, contents, user):
        barrier = Barrier(len(contents))
        original_read_rows = organisation_importer._read_rows

        def read_before_both_imports_take_locks(upload):
            result = original_read_rows(upload)
            barrier.wait(timeout=15)
            return result

        with patch.object(organisation_importer, "_read_rows", new=read_before_both_imports_take_locks):
            with ThreadPoolExecutor(max_workers=len(contents)) as executor:
                futures = [executor.submit(self.run_import_in_thread, content, user) for content in contents]
                results = []
                for future in futures:
                    try:
                        results.append(future.result(timeout=20))
                    except OrganisationImportError as error:
                        results.append(error)
        return results

    def test_concurrent_updates_and_link_additions_do_not_duplicate_records_or_history(self):
        user = create_importer()
        organisation = Organisation.objects.create(
            name="Old Council", gss_code="E06000001", organisation_type="council"
        )
        initial_history_count = organisation.history.count()
        attempts = [Event(), Event()]

        def run_import(attempt):
            def track_lock(execute, sql, params, many, context):
                if "pg_advisory_xact_lock" in sql:
                    attempt.set()
                return execute(sql, params, many, context)

            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '15s'")
                with connection.execute_wrapper(track_lock):
                    return import_organisations(
                        BytesIO(b"Organisation,GSS code,Type,Domains\nRenamed Council,E06000001,Council,new.gov.uk\n"),
                        user=user,
                    )
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            with transaction.atomic():
                Organisation.objects.select_for_update().get(pk=organisation.pk)
                futures = [executor.submit(run_import, attempt) for attempt in attempts]
                attempted_locks = [attempt.wait(timeout=5) for attempt in attempts]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(attempted_locks, [True, True])
        self.assertEqual(sum(result.updated for result in results), 1)
        self.assertEqual(sum(result.unchanged for result in results), 1)
        self.assertEqual(Organisation.objects.count(), 1)
        self.assertEqual(Organisation.objects.get().name, "Renamed Council")
        self.assertEqual(AllowedEmailDomain.objects.count(), 1)
        self.assertEqual(AllowedEmailDomain.history.count(), 1)
        self.assertEqual(OrganisationEmailDomain.objects.count(), 1)
        self.assertEqual(organisation.history.count(), initial_history_count + 1)
        self.assertEqual(OrganisationEmailDomain.history.count(), 1)

    def test_concurrent_new_councils_can_share_a_new_domain_without_duplicate_allowlist_entries(self):
        user = create_importer()
        results = self.import_simultaneously(
            [
                f"Organisation,GSS code,Type,Domains\nCouncil {code},{code},Council,shared.gov.uk\n".encode()
                for code in ("E06000001", "E06000002")
            ],
            user,
        )
        self.assertEqual(sum(result.created for result in results), 2)
        self.assertEqual(Organisation.objects.count(), 2)
        self.assertEqual(AllowedEmailDomain.objects.count(), 1)
        self.assertEqual(AllowedEmailDomain.history.count(), 1)
        self.assertEqual(OrganisationEmailDomain.objects.count(), 2)
        self.assertEqual(OrganisationEmailDomain.history.count(), 2)

    def test_concurrent_imports_of_a_new_gss_code_create_once_then_report_unchanged(self):
        user = create_importer()
        content = b"Organisation,GSS code,Type,Domains\nTest Council,E06000001,Council,shared.gov.uk\n"
        results = self.import_simultaneously([content, content], user)
        self.assertEqual(sum(result.created for result in results), 1)
        self.assertEqual(sum(result.unchanged for result in results), 1)
        self.assertEqual(Organisation.objects.count(), 1)
        self.assertEqual(Organisation.history.count(), 1)
        self.assertEqual(AllowedEmailDomain.history.count(), 1)
        self.assertEqual(OrganisationEmailDomain.history.count(), 1)

    def test_refresh_rejects_new_save_targets_written_outside_the_lock_protocol(self):
        user = create_importer()
        council = Organisation.objects.create(name="Other Council", organisation_type="council", gss_code="E06000002")
        discovered, release = Event(), Event()

        def pause_after_row_locks(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if 'FROM "webcaf_organisation"' in sql and "FOR UPDATE" in sql:
                discovered.set()
                if not release.wait(timeout=15):
                    raise AssertionError("Import not released")
            return result

        def run():
            with connection.execute_wrapper(pause_after_row_locks):
                return self.run_import_in_thread(
                    b"Organisation,GSS code,Type,Domains\nTest Council,E06000001,Council,new.gov.uk\n", user
                )

        with ThreadPoolExecutor(max_workers=1) as executor:
            imported = executor.submit(run)
            try:
                self.assertTrue(discovered.wait(timeout=5))
                # Deliberately bypass Admin's advisory locks, like an external bulk writer.
                Organisation.objects.filter(pk=council.pk).update(gss_code="E06000001")
            finally:
                release.set()
            with self.assertRaises(OrganisationImportError) as caught:
                imported.result(timeout=20)
        self.assertEqual(caught.exception.issues[0].field, "Database")
        council.refresh_from_db()
        self.assertEqual(council.name, "Other Council")
        self.assertEqual(council.history.count(), 1)
        self.assertFalse(AllowedEmailDomain.objects.exists())
        self.assertFalse(OrganisationEmailDomain.objects.exists())

    def test_concurrent_imports_cannot_create_normalised_name_conflicts(self):
        user = create_importer()
        results = self.import_simultaneously(
            [
                b"Organisation,GSS code,Type\nTest Council,E06000001,Council\n",
                b"Organisation,GSS code,Type\ntest  COUNCIL,E06000002,Council\n",
            ],
            user,
        )
        errors = [result for result in results if isinstance(result, OrganisationImportError)]
        self.assertEqual(len(errors), 1)
        self.assertTrue(any("name belongs to another organisation" in issue.message for issue in errors[0].issues))
        self.assertEqual(Organisation.objects.count(), 1)
        self.assertEqual(Organisation.history.count(), 1)

    def test_unrelated_organisation_domain_and_link_can_be_edited_during_import(self):
        user = create_importer()
        imported = Organisation.objects.create(name="Test Council", gss_code="E06000001", organisation_type="council")
        domain = AllowedEmailDomain.objects.create(domain="imported.gov.uk")
        OrganisationEmailDomain.objects.create(organisation=imported, domain=domain)
        unrelated = Organisation.objects.create(
            name="Unrelated Council", gss_code="E06000002", organisation_type="council"
        )
        unrelated_domain = AllowedEmailDomain.objects.create(domain="unrelated.gov.uk")
        unrelated_link = OrganisationEmailDomain.objects.create(organisation=unrelated, domain=unrelated_domain)
        validation_started, continue_import = Event(), Event()
        original_plan_rows = organisation_importer._plan_rows

        def pause_with_import_locks_held(*args, **kwargs):
            planned = original_plan_rows(*args, **kwargs)
            validation_started.set()
            if not continue_import.wait(timeout=15):
                raise AssertionError("The paused import was not released.")
            return planned

        with patch.object(organisation_importer, "_plan_rows", new=pause_with_import_locks_held):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(
                    self.run_import_in_thread,
                    b"Organisation,GSS code,Type,Domains\nTest Council,E06000001,Council,imported.gov.uk\n",
                    user,
                )
                try:
                    self.assertTrue(validation_started.wait(timeout=10))
                    with transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute("SET LOCAL lock_timeout = '1s'")
                        unrelated.name = "Edited Unrelated Council"
                        unrelated.save()
                        unrelated_domain.domain = "edited-unrelated.gov.uk"
                        unrelated_domain.save()
                        unrelated_link.status = OrganisationEmailDomain.Status.RETIRED
                        unrelated_link.save()
                finally:
                    continue_import.set()
                result = future.result(timeout=20)
        self.assertEqual(result.unchanged, 1)
        unrelated.refresh_from_db()
        unrelated_domain.refresh_from_db()
        unrelated_link.refresh_from_db()
        self.assertEqual(unrelated.name, "Edited Unrelated Council")
        self.assertEqual(unrelated_domain.domain, "edited-unrelated.gov.uk")
        self.assertEqual(unrelated_link.status, OrganisationEmailDomain.Status.RETIRED)

    def test_reconciliation_is_refreshed_after_waiting_for_an_admin_edit(self):
        user = create_importer()
        council = Organisation(name="Test Council", organisation_type="council")
        Organisation.objects.bulk_create([council])
        lock_attempted = Event()

        def run_import():
            def track_lock(execute, sql, params, many, context):
                if "FOR UPDATE" in sql and f'"{Organisation._meta.db_table}"' in sql:
                    lock_attempted.set()
                return execute(sql, params, many, context)

            with connection.execute_wrapper(track_lock):
                return self.run_import_in_thread(b"Organisation,GSS code,Type\nTest Council,E06000001,Council\n", user)

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                Organisation.objects.select_for_update().get(pk=council.pk)
                future = executor.submit(run_import)
                self.assertTrue(lock_attempted.wait(timeout=5))
                council.gss_code = "E06000001"
                council.save()
            result = future.result(timeout=20)
        self.assertEqual((result.created, result.updated, result.unchanged), (0, 0, 1))
        self.assertEqual(Organisation.objects.get(gss_code="E06000001").pk, council.pk)

    def test_missing_domain_created_by_admin_during_import_is_reused(self):
        user = create_importer()
        original_save_domain = organisation_importer._save_domain

        def admin_creates_domain():
            try:
                domain = AllowedEmailDomain(domain="shared.gov.uk")
                domain._history_user = user
                domain.save()
                return domain.pk
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as executor:

            def save_after_admin_created_domain(domain, user, row_number):
                executor.submit(admin_creates_domain).result(timeout=10)
                return original_save_domain(domain, user, row_number)

            with patch.object(organisation_importer, "_save_domain", new=save_after_admin_created_domain):
                result = import_organisations(
                    BytesIO(b"Organisation,GSS code,Type,Domains\nTest Council,E06000001,Council,shared.gov.uk\n"),
                    user=user,
                )
        self.assertEqual(result.created, 1)
        self.assertEqual(OrganisationEmailDomain.objects.get().domain, AllowedEmailDomain.objects.get())
        self.assertEqual(AllowedEmailDomain.history.count(), 1)
        self.assertEqual(OrganisationEmailDomain.history.count(), 1)
