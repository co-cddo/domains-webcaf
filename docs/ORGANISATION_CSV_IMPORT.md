# Council organisation CSV import

## Purpose

The Django Admin import creates and updates Council organisations by GSS code, including combined authorities and
the Greater London Authority (GLA).
It does not create or update users, user profiles, memberships or roles. User onboarding is handled separately.
MHCLG and Independent assurer organisations remain managed in Django Admin, outside this council import.

## Access

Open `/admin/webcaf/organisation/` and select **Import councils from CSV**. A template is available on that page or
at `/admin/webcaf/organisation/import-org-csv-template/`.

The upload page, preview/import actions and template download require an active staff account with
`webcaf.add_organisation`. Staff without it are refused and do not see the import link. Opening the page does not
authorise every possible CSV write. The complete plan is checked before anything is saved:

- Creating councils requires `webcaf.add_organisation` (also the entry permission above).
- Updating existing councils requires `webcaf.change_organisation`, including domain-only updates, which save the
  council and its history under the current import behaviour.
- Creating missing allowed email domains requires `webcaf.add_allowedemaildomain`.
- Creating council/domain associations requires `webcaf.add_organisationemaildomain`.

Reusing an existing domain requires no domain-add or domain-change permission. Existing links are never changed by
this importer, so no link-change permission is needed. Unchanged councils and links need no additional write
permissions and generate no history. Missing permissions are reported against the affected CSV rows; the entire
file is rejected without any organisation, domain, link or history writes. The service also enforces these checks
when called outside the upload view.

## CSV schema

```csv
Organisation,GSS code,Type,Domains
Example Council,E06000001,Council,example.gov.uk;shared.gov.uk
Example Combined Authority,E47000001,Council,shared.gov.uk
Greater London Authority,E61000001,Council,
```

- `Organisation`: required name, validated using the organisation Admin form.
- `GSS code`: required, unique and in the accepted ONS code list used by Django Admin.
- `Type`: required; the exact label `Council`, including combined authorities and GLA.
- `Domains`: optional column and value; semicolon-separated domains, added to the organisation's links.

Combined authority and Greater London Authority are **derived council subtypes**, not CSV type values.
GLA uses `E61000001`, whose `E61` prefix derives the subtype **Greater London Authority**. The London regional code
`E12000007` remains invalid, as do unassigned `E61` codes: a supported prefix does not bypass the accepted-code lookup.
The importer displays the subtype from `Organisation.council_subtype` without storing it or maintaining a separate
mapping. See
[Organisation types](ORGANISATION_TYPES.md) for subtype rules, the accepted code list and how to update it.

Header order does not matter. All three required columns must be present; `Domains` may be omitted. The downloadable
template includes all four columns. Missing, unexpected, duplicate and unsupported headers are identified explicitly,
alongside the expected schema.

This replaces the central-government import at the same URLs. `Contact email`, `Organisation ID`, legacy `Reference`,
`Lead Government Department` and `Email1` to `Email6` columns are rejected. Convert old files, including the CS-458 v3
dataset, explicitly to this schema: GSS code is the matching key, not an organisation ID or generated reference.

Files must be UTF-8 (a UTF-8 BOM is accepted), at most 5 MiB, and contain at least one council. Completely empty
lines are ignored. Incorrect column counts, malformed CSV and invalid encoding are rejected. Error row numbers refer
to physical CSV lines, including the header and any multiline quoted fields.

## Matching and validation

An existing GSS code identifies an update, including a renamed council. A code belonging to any record that is not
already of type Council (including an unclassified record) rejects the entire import with a conflict message. The
importer never silently changes another organisation's type, overwrites its GSS code or merges records.

A new GSS code identifies a possible new council, subject to the reconciliation checks below. Duplicate GSS codes
or names in a file reject the entire import. Name comparison for duplicate detection and reconciliation ignores case
and repeated whitespace. Name conflicts with other organisations are rejected. Each proposed organisation is
validated by the same form as Django Admin, including the accepted GSS code list, name length and uniqueness.
The shared Admin/import form also rejects names matching another record after this normalisation, while allowing
the current record to retain its own name or change its display capitalisation/spacing.

## Preview and import

The upload page offers two explicit actions:

- **Preview only** validates the complete file using the same matching, reconciliation, domain and planned-write
  permission checks as an import. It reports proposed creates, updates, unchanged rows, derived subtypes and existing
  councils absent from the file. It does not save organisations, allowed email domains, associations or history.
- **Validate and import** validates the complete file again against current records and applies the changes in one
  transaction. Only use this action after the dataset, domains and their council associations have been approved.

The preview is a point-in-time check, not dataset approval or a reservation of the proposed changes. To import after
preview, select the approved file again and choose **Validate and import**. Changes to existing records since the
preview may affect validation, matching and the resulting counts.

Submitting without an action defaults to preview, including when pressing Enter in the upload form. Tools posting to
the upload URL must supply `action=import` to save; `action=preview` validates without saving. Unknown actions are rejected.

## Domain imports and sign-in eligibility

**Only import approved domain data.** Creating an `AllowedEmailDomain` record changes eligibility for sign-in.
Domains **and their council associations** must be reviewed and approved as part of dataset sign-off before the
CS-459 import takes place. This is an **operational check**, not a separate approval workflow within WebCAF. The
importer has no approval model or CSV approval flag, and uploading a file is not itself domain approval.

The application enforces the model permissions listed above so that the importer cannot bypass the existing Django
Admin domain-management controls. Before choosing **Validate and import**, staff must ensure the uploaded data has
received dataset sign-off; a domain's presence in the file or a successful preview is not evidence of approval.

The importer validates all supplied domains, creates missing allowed email domains once and links them to the
councils. Domain and link history records identify the importing staff member and CSV row. Domain behaviour is:

- A blank or omitted domains cell preserves all existing links.
- Populated domains cells are additive: they do not remove or replace existing links.
- Domain names use the existing canonicalisation rules: lowercase, IDNA ASCII encoding and no trailing dot.
- A domain may be shared by several councils. Repeated domains create no duplicate domains or links.
- No primary domain is automatically selected or demoted.
- A supplied retired link blocks import pending explicit Admin review rather than being silently reactivated.

Removal, replacement and primary/retired link changes remain explicit Admin operations.

## Reconciliation before creating councils

For each previously unseen GSS code, the importer checks existing **Council records without GSS codes** for:

1. A name matching after case and whitespace normalisation.
2. An overlapping linked email domain, including retired links.

MHCLG, Independent assurer and unclassified records are not reconciliation candidates. Their existing names and
GSS codes are still protected by conflict checks and model uniqueness validation.

Potential matches are review signals, **not proof that two councils are the same**. Shared domains may produce
multiple candidates. Any candidates block the entire file and are listed with IDs, reasons and links to Django Admin.
The importer performs no fuzzy-name inference: a renamed council with neither a matching normalised name nor a shared
linked domain cannot be identified automatically and requires dataset review before upload.

To resolve candidates:

1. Review the candidates and any conflicting data before retrying.
2. If a candidate is the same council, populate its GSS code in Django Admin using an account with organisation
   change permission. If all candidates are different councils, explicitly create the new council with its correct
   GSS code in Admin, leaving the unrelated candidates unchanged.
3. Re-upload the file to match the confirmed council by GSS code. Admin history records the acting user and the
   creation or change.

There is no unchecked "ignore matches" option. Merges and changes to existing GSS codes require an explicit action
outside the importer.

## Atomicity, results and audit

The complete file is validated before any organisation, allowed domain or domain link is saved. All detected row
problems are shown together. Database-dependent checks and writes run in one transaction. A PostgreSQL
transaction-scoped advisory lock serialises CSV imports, including imports of previously unseen GSS codes or domains.
Identity-scoped advisory locks coordinate the importer with organisation Admin creates, edits and history restores.
Each writer reserves all its destination names and GSS codes in one stable, sorted batch before taking organisation
row locks. The importer reserves the whole file's identities up front, including unassigned codes; its shared
validation form takes no additional locks later. Admin reserves the submitted name/code and locks the current
organisation row before validation. Conflicts are checked after lock waits. This prevents normalized-name clashes
and stops a concurrent GSS assignment from adding an unlocked save target to the import's refreshed plan.
The importer also rejects a refreshed save target outside its locked set if another writer bypasses this protocol.

Admin change and history-restore pages include a signed revision token tied to the live record's fields and audit
revision. A POST compares it against the locked live record, rejecting missing, invalid or stale revisions with an
instruction to reload and review. This prevents an old browser submission or a form loaded before a lock wait from
overwriting imported changes, including domain-only imports. History restores deliberately display historical
values, but their revision baseline is the live record when the restore page opens. They run inside a transaction
and cannot bypass the identity, row-lock or stale-edit checks. No revision column or migration is needed.

Organisation, domain and link row locks are limited to matched records, name-conflict/reconciliation candidates and
the supplied domains and relevant links, in that order. Unrelated Admin edits do not acquire the import lock and are
not blocked by blanket row locks. Organisation data and links are refreshed after lock waits; uniqueness constraints
protect against conflicting new records from other writers. Absence reporting is a point-in-time view, not a lock on
all absent councils.

Import planning builds normalized-name and legacy-domain lookup indexes once from this refreshed state. Shared
form validation and reconciliation reuse them instead of loading or scanning all organisation names for every CSV
row. Admin edits retain their live name-conflict check under the identity and row locks described above.

These coordination guarantees apply to the CSV importer and Django Admin, not arbitrary SQL, bulk writes or
standalone form validation outside a transaction. Any new organisation-writing entrypoint must use the same identity
locks, row locks and revalidation in a transaction; no database-wide normalised-name constraint or data cleanup is
introduced.

A validation, lock or persistence failure rolls back the whole import, including newly created domains, links,
councils and their history. Database sequences may advance even when their transaction is rolled back.

After a successful import the page shows:

- Councils created, updated and unchanged. Adding a domain link counts as a council update.
- Per-council changes, linked domains and derived council subtypes.
- Existing **Council records** absent from the file, including combined authorities and councils without GSS codes.
  These records are not changed or deleted; omission is only reported for staff review. Other organisation types
  and unclassified records are excluded from the absence list.

No record or history entry is written for an unchanged council. Application logs contain only counts or a generic
rejection message, never raw CSV rows, filenames, full email addresses or database exception details. Development SQL
logging withholds queries containing `@` through a dedicated database console handler, including records propagated
from child loggers such as `django.db.backends.schema`. Application console logging uses a separate handler and is
not suppressed by this SQL-specific filter.

Refreshing a successful import POST re-runs validation and import, but an identical upload is idempotent. Refreshing a
preview POST only re-runs preview and never imports the file. There is no persistent uploaded-file storage, automatic
reconciliation workflow or new import-job model.

## Before live use

- Obtain dataset sign-off covering domains and their council associations before the CS-459 import. This is the
  agreed operational approval process; it is not a pending in-application approval feature.
- Verify that the importing staff have the permissions required for the file's planned writes.
- Confirm that manual reconciliation with existing Django Admin history and the documented candidate rules meets
  AC14's review and audit requirements.
- Resolve source-dataset discrepancies before the CS-459 import. GLA must use its accepted organisation code
  `E61000001` and type `Council`; the London regional code `E12000007` is rejected, as in Django Admin. Do not bypass
  validation or invent a new type. Preview the complete 333-row draft without saving before the approved import.
- CS-680 migrations remove contact, parent and generated-reference fields. Do not restore these fields or run the
  removal migrations against an existing database without the required operational approval. Sandbox resets,
  profile deletions and export-bucket cleanup are separate operations, not part of this importer.
