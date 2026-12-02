"""Validate a council CSV completely, then apply it in one transaction.

The agreed CSV schema is defined by CSV_HEADERS below. Domains and their council
associations must be approved through dataset sign-off before the CS-459 import.
That is an operational check, not a separate approval workflow in WebCAF. The
importer enforces the model permissions needed for each planned write and records
the importing user in history; creating an allowed domain changes sign-in eligibility.
"""

import csv
from collections import defaultdict
from copy import copy
from dataclasses import dataclass, field
from io import StringIO

from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import Q
from django.forms.models import model_to_dict

from webcaf.webcaf.forms.organisation import OrganisationAdminForm
from webcaf.webcaf.models import AllowedEmailDomain, Organisation, OrganisationEmailDomain
from webcaf.webcaf.utils.organisation_names import lock_organisation_identities, normalise_organisation_name

REQUIRED_HEADERS = ("Organisation", "GSS code", "Type")
OPTIONAL_HEADERS = ("Domains",)
CSV_HEADERS = REQUIRED_HEADERS + OPTIONAL_HEADERS
LEGACY_HEADERS = ("Reference", "Lead Government Department", *(f"Email{number}" for number in range(1, 7)))
UNSUPPORTED_HEADERS = ("Contact email", *LEGACY_HEADERS)
MAX_CSV_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True)
class ReconciliationCandidate:
    pk: int
    name: str
    reason: str


@dataclass(frozen=True)
class ImportIssue:
    row_number: int | None
    field: str
    message: str
    candidates: tuple[ReconciliationCandidate, ...] = ()


class OrganisationImportError(Exception):
    def __init__(self, issues):
        # Exception text must be safe even if captured by application monitoring.
        super().__init__("The organisation CSV could not be imported. Nothing was saved.")
        self.issues = issues


@dataclass
class CouncilRow:
    number: int
    name: str
    gss_code: str
    type_label: str
    domains: tuple[str, ...]


@dataclass
class OrganisationChange:
    pk: int | None
    name: str
    gss_code: str
    council_subtype: str | None
    action: str
    details: list[str]


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    changes: list[OrganisationChange] = field(default_factory=list)
    missing_organisations: list[Organisation] = field(default_factory=list)
    preview: bool = False


@dataclass
class PlannedOrganisation:
    row: CouncilRow
    organisation: Organisation
    is_new: bool
    details: list[str]
    domains_to_link: list[AllowedEmailDomain]


def _header_issues(headers):
    issues = []
    missing = [header for header in REQUIRED_HEADERS if header not in headers]
    unsupported = list(dict.fromkeys(header for header in headers if header in UNSUPPORTED_HEADERS))
    unexpected = list(dict.fromkeys(header for header in headers if header not in (*CSV_HEADERS, *UNSUPPORTED_HEADERS)))
    duplicates = list(dict.fromkeys(header for header in headers if headers.count(header) > 1))
    for label, columns in (
        ("Missing required columns", missing),
        ("Unsupported columns", unsupported),
        ("Unexpected columns", unexpected),
        ("Duplicate columns", duplicates),
    ):
        if columns:
            issues.append(ImportIssue(1, "Headers", f"{label}: {', '.join(columns)}."))
    if issues:
        issues.append(ImportIssue(1, "Headers", f"Expected CSV schema: {', '.join(CSV_HEADERS)}."))
    return issues


def _read_rows(upload):
    contents = upload.read(MAX_CSV_BYTES + 1)
    if len(contents) > MAX_CSV_BYTES:
        raise OrganisationImportError([ImportIssue(None, "File", "The CSV must be no larger than 5 MiB.")])
    try:
        text = contents.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise OrganisationImportError([ImportIssue(None, "File", "Upload a UTF-8 encoded CSV file.")]) from None

    reader = csv.reader(StringIO(text, newline=""), strict=True)
    rows, issues = [], []
    try:
        headers = next(reader, [])
        if header_issues := _header_issues(headers):
            raise OrganisationImportError(header_issues)
        while True:
            row_number = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            if not values:  # Ignore completely empty lines, not rows of empty cells.
                continue
            if len(values) != len(headers):
                issues.append(
                    ImportIssue(row_number, "Columns", f"Expected {len(headers)} values; found {len(values)}.")
                )
            row = dict(zip(headers, values))
            domains = tuple(value.strip() for value in row.get("Domains", "").split(";") if value.strip())
            rows.append(
                CouncilRow(
                    number=row_number,
                    name=row.get("Organisation", "").strip(),
                    gss_code=row.get("GSS code", "").strip(),
                    type_label=row.get("Type", "").strip(),
                    domains=domains,
                )
            )
    except csv.Error:
        issues.append(ImportIssue(reader.line_num, "File", "Malformed CSV. Check quoting and column separators."))
    if not rows:
        issues.append(ImportIssue(None, "File", "The CSV must contain at least one organisation."))
    return rows, issues


def _duplicate_issues(rows):
    issues = []
    for attribute, label, normalise in (
        ("gss_code", "GSS code", str),
        ("name", "Organisation", normalise_organisation_name),
    ):
        occurrences = defaultdict(list)
        for row in rows:
            value = normalise(getattr(row, attribute))
            if value:
                occurrences[value].append(row.number)
        for row_numbers in occurrences.values():
            if len(row_numbers) > 1:
                message = f"Duplicate {label.lower()} in rows {', '.join(map(str, row_numbers))}."
                issues.extend(ImportIssue(number, label, message) for number in row_numbers)
    return issues


def _validate_domains(row, issues):
    domains = []
    for value in row.domains:
        try:
            domain = AllowedEmailDomain(domain=value)
            domain.clean()
            domain.full_clean(validate_unique=False)
        except ValidationError as error:
            issues.extend(ImportIssue(row.number, "Domains", message) for message in error.messages)
        else:
            if domain.domain not in domains:
                domains.append(domain.domain)
    return domains


def _reconciliation_candidates(name_matches, domains, legacy_by_domain):
    matching_names = {
        pk: organisation
        for pk, organisation in name_matches.items()
        if organisation.organisation_type == "council" and not organisation.gss_code
    }
    matching_domains = {}
    for domain in domains:
        matching_domains.update(legacy_by_domain.get(domain, {}))
    candidates = []
    # Preserve stable discovery order and report each candidate once, even when
    # several domains and the normalized name all match the same council.
    for pk, organisation in sorted((matching_names | matching_domains).items()):
        reasons = []
        if pk in matching_names:
            reasons.append("matching name")
        if pk in matching_domains:
            reasons.append("shared email domain (not proof of identity)")
        candidates.append(ReconciliationCandidate(organisation.pk, organisation.name, "; ".join(reasons)))
    return tuple(candidates)


def _organisation_form(row, existing, form_class, issues, organisation_names):
    instance = copy(existing) if existing else Organisation()
    data = model_to_dict(instance, fields=form_class.base_fields)
    data.update(name=row.name, gss_code=row.gss_code, organisation_type=Organisation.get_type_id(row.type_label))
    # Feed unknown types to the actual form to retain its standard choice error.
    if row.type_label and data["organisation_type"] is None:
        data["organisation_type"] = row.type_label
    form = form_class(data=data, instance=instance, organisation_names=organisation_names)
    if not form.is_valid():
        for name, errors in form.errors.items():
            label = str(form.fields[name].label) if name in form.fields else "Organisation"
            issues.extend(ImportIssue(row.number, label, str(error)) for error in errors)
    if not row.gss_code and not form.errors.get("__all__"):
        issues.append(ImportIssue(row.number, "GSS code", "A GSS code is required for every council import row."))
    if not form.errors.get("organisation_type") and Organisation.get_type_id(row.type_label) != "council":
        issues.append(
            ImportIssue(
                row.number,
                "Type",
                "Only Council rows can be imported. Combined authorities and the Greater London Authority "
                "must also use Council.",
            )
        )
    return form.instance


def _change_details(existing, organisation):
    if existing is None:
        return ["Organisation created."]
    details = []
    if existing.name != organisation.name:
        details.append(f"Name: {existing.name} → {organisation.name}.")
    return details


def _plan_rows(rows, organisations, domains, links, form_class, issues):
    by_gss = {organisation.gss_code: organisation for organisation in organisations if organisation.gss_code}
    by_name = defaultdict(dict)
    legacy_by_domain = defaultdict(dict)
    # Build once from the post-lock refresh, never from pre-lock discovery or a
    # cross-import cache. Preserve all case/whitespace-equivalent legacy records.
    for organisation in organisations:
        by_name[normalise_organisation_name(organisation.name)][organisation.pk] = organisation
        if organisation.organisation_type == "council" and not organisation.gss_code:
            for domain in links.get(organisation.pk, {}):
                legacy_by_domain[domain][organisation.pk] = organisation
    planned = []
    for row in rows:
        existing = by_gss.get(row.gss_code)
        if existing is not None and existing.organisation_type != "council":
            issues.append(
                ImportIssue(
                    row.number,
                    "GSS code",
                    f"This code belongs to organisation ID {existing.pk} with type "
                    f"{existing.get_organisation_type_display() or 'not set'}. Only existing Council records can be "
                    "updated. Resolve the conflict explicitly in Django Admin outside the importer.",
                )
            )
        domain_names = row.domains
        name_matches = by_name.get(normalise_organisation_name(row.name), {})
        organisation = _organisation_form(row, existing, form_class, issues, by_name)
        if existing is None:
            candidates = _reconciliation_candidates(name_matches, domain_names, legacy_by_domain)
            if candidates:
                issues.append(
                    ImportIssue(
                        row.number,
                        "Reconciliation",
                        "Potential existing Council record without a GSS code. Review the candidates and explicitly "
                        "set the confirmed organisation's GSS code in Django Admin before re-uploading. "
                        "If all candidates are different organisations, explicitly add the new organisation in Admin "
                        "after review, then re-upload. Admin history records either decision. "
                        "Do not overwrite a different GSS code or merge organisations automatically.",
                        candidates,
                    )
                )
        if any(pk != organisation.pk for pk in name_matches):
            issues.append(
                ImportIssue(
                    row.number,
                    "Organisation",
                    "This name belongs to another organisation. Resolve the conflict in "
                    "Django Admin; never overwrite a different GSS code.",
                )
            )
        details = _change_details(existing, organisation)
        new_domains = []
        existing_links = links.get(organisation.pk, {})
        for name in domain_names:
            # Share the same unsaved instance across rows so each canonical domain
            # is created once, after the entire file has passed validation.
            domain = domains.setdefault(name, AllowedEmailDomain(domain=name))
            if name not in existing_links:
                new_domains.append(domain)
                details.append(f"Email domain linked: {name}.")
            elif existing_links[name].status == OrganisationEmailDomain.Status.RETIRED:
                issues.append(
                    ImportIssue(
                        row.number, "Domains", f"The link for {name} is retired. Review it in Django Admin first."
                    )
                )
        planned.append(PlannedOrganisation(row, organisation, existing is None, details, new_domains))
    return planned


def _save_domain(domain, user, row_number):
    if domain.pk is not None:
        return domain
    try:
        with transaction.atomic():
            domain._history_user = user
            domain._change_reason = f"Council CSV import, row {row_number}"
            domain.save()
    except (IntegrityError, ValidationError):
        # A concurrent import or domain administrator may have created it since
        # preflight. The savepoint rolls back any partial write and its history.
        existing = AllowedEmailDomain.objects.filter(domain=domain.domain).first()
        if existing is None:
            raise
        return existing
    return domain


def _permission_issues(planned, user):
    permissions = {
        permission: user.has_perm(permission)
        for permission in (
            "webcaf.change_organisation",
            "webcaf.add_allowedemaildomain",
            "webcaf.add_organisationemaildomain",
        )
    }
    issues = []
    for plan in planned:
        required = []
        # Domain-only updates also save the existing organisation and its history.
        if not plan.is_new and plan.details:
            required.append("webcaf.change_organisation")
        if any(domain.pk is None for domain in plan.domains_to_link):
            required.append("webcaf.add_allowedemaildomain")
        if plan.domains_to_link:
            required.append("webcaf.add_organisationemaildomain")
        for permission in required:
            if not permissions[permission]:
                issues.append(
                    ImportIssue(
                        plan.row.number,
                        "Permissions",
                        f"Missing required permission: {permission}. Ask an administrator to grant it before "
                        "importing this row.",
                    )
                )
    return issues


def _save_plan(planned, organisations, user):
    saved_domains = {}
    for plan in planned:
        organisation = plan.organisation
        if plan.is_new or plan.details:
            organisation._history_user = user
            organisation._change_reason = f"Council CSV import, row {plan.row.number}"
            organisation.save()
        for domain in plan.domains_to_link:
            if domain.domain not in saved_domains:
                saved_domains[domain.domain] = _save_domain(domain, user, plan.row.number)
            domain = saved_domains[domain.domain]
            link = OrganisationEmailDomain(organisation=organisation, domain=domain)
            link._history_user = user
            link._change_reason = f"Council CSV import, row {plan.row.number}"
            link.full_clean()
            link.save()
    return _summarise_plan(planned, organisations)


def _summarise_plan(planned, organisations, *, preview=False):
    result = ImportResult(preview=preview)
    imported_ids = set()
    for plan in planned:
        organisation = plan.organisation
        details = plan.details
        if plan.is_new:
            result.created += 1
            action = "Would create" if preview else "Created"
            if preview:
                details = ["Organisation would be created.", *details[1:]]
        elif plan.details:
            result.updated += 1
            action = "Would update" if preview else "Updated"
        else:
            result.unchanged += 1
            action = "Unchanged"
        imported_ids.add(organisation.pk)
        result.changes.append(
            OrganisationChange(
                organisation.pk,
                organisation.name,
                organisation.gss_code,
                organisation.council_subtype,
                action,
                details,
            )
        )
    result.missing_organisations = sorted(
        (
            organisation
            for organisation in organisations
            if organisation.organisation_type == "council" and organisation.pk not in imported_ids
        ),
        key=lambda organisation: organisation.name.casefold(),
    )
    return result


def _lock_import_state(rows):
    # Serialize CSV imports even when matching organisations/domains do not exist.
    # The transaction-scoped advisory lock is private to this importer; ordinary
    # Admin edits do not acquire it. "WCAF", 1 identifies the council importer.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [0x57434146, 1])

    # Admin reserves the same destination identities before taking row locks.
    # Include unassigned codes so no newly matching row can enter the refreshed
    # plan without first participating in this protocol.
    lock_organisation_identities(names=(row.name for row in rows), gss_codes=(row.gss_code for row in rows))
    codes = {row.gss_code for row in rows if row.gss_code}
    names = {normalise_organisation_name(row.name) for row in rows}
    domain_names = {name for row in rows for name in row.domains}
    organisations = list(Organisation.objects.order_by("pk"))
    relevant_ids = {
        organisation.pk
        for organisation in organisations
        if organisation.gss_code in codes or normalise_organisation_name(organisation.name) in names
    }
    legacy_ids = {
        organisation.pk
        for organisation in organisations
        if organisation.organisation_type == "council" and not organisation.gss_code
    }
    relevant_ids.update(
        OrganisationEmailDomain.objects.filter(
            organisation_id__in=legacy_ids, domain__domain__in=domain_names
        ).values_list("organisation_id", flat=True)
    )
    # Keep a stable organisation -> domain -> link lock order. Recheck codes in
    # the locking query in case an Admin assigned a code during discovery.
    relevant_ids = set(
        Organisation.objects.filter(Q(pk__in=relevant_ids) | Q(gss_code__in=codes))
        .select_for_update()
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    domains = {
        domain.domain: domain
        for domain in AllowedEmailDomain.objects.filter(domain__in=domain_names).select_for_update().order_by("pk")
    }
    list(
        OrganisationEmailDomain.objects.filter(organisation_id__in=relevant_ids, domain__domain__in=domain_names)
        .select_for_update(of=("self",))
        .order_by("pk")
    )

    # Refresh after any lock wait: a concurrent Admin may have renamed a council,
    # confirmed its GSS code, or changed a link. Other organisations are read-only
    # inputs to name checks, reconciliation and the point-in-time absence report.
    organisations = list(Organisation.objects.order_by("pk"))
    if any(organisation.gss_code in codes and organisation.pk not in relevant_ids for organisation in organisations):
        # Fail closed for writers outside the Admin/import protocol as well: a
        # refresh must never turn a previously unrelated, unlocked row into a save target.
        raise OperationalError("An organisation identity changed outside the import locking protocol.")
    links = defaultdict(dict)
    for link in OrganisationEmailDomain.objects.filter(domain__domain__in=domain_names).select_related("domain"):
        links[link.organisation_id][link.domain.domain] = link
    return organisations, domains, links


def import_organisations(upload, *, user, form_class=OrganisationAdminForm, preview=False):
    """Validate every row, then either report the plan without saves or import it atomically."""
    if not user.is_active or not user.is_staff or not user.has_perm("webcaf.add_organisation"):
        raise OrganisationImportError(
            [ImportIssue(None, "Permissions", "An active staff account with webcaf.add_organisation is required.")]
        )
    rows, issues = _read_rows(upload)
    issues.extend(_duplicate_issues(rows))
    # Domain syntax/canonicalisation needs no database access. Do it before
    # taking locks, while retaining all errors for the full-file report.
    for row in rows:
        row.domains = tuple(_validate_domains(row, issues))
    try:
        with transaction.atomic():
            organisations, domains, links = _lock_import_state(rows)
            planned = _plan_rows(rows, organisations, domains, links, form_class, issues)
            issues.extend(_permission_issues(planned, user))
            if issues:
                raise OrganisationImportError(issues)
            if preview:
                return _summarise_plan(planned, organisations, preview=True)
            return _save_plan(planned, organisations, user)
    except (IntegrityError, OperationalError, ValidationError):
        # Do not include the exception or traceback: PostgreSQL may include a
        # complete failing row, potentially including personal data, in the detail.
        raise OrganisationImportError(
            [
                ImportIssue(
                    None,
                    "Database",
                    "A record changed, could not be locked or failed validation during import. Nothing was saved. "
                    "Review the current organisations and domains, then upload the file again.",
                )
            ]
        ) from None
