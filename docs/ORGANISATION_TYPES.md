# Organisation types and council subtypes

LG WebCAF has three organisation types, set in Django Admin:

| Type | Stored value | GSS code |
|---|---|---|
| Council | `council` | Required: a unique GSS code from the accepted ONS code list of English councils, combined authorities and the Greater London Authority (see below) |
| MHCLG | `mhclg` | Optional, usually blank |
| Independent assurer | `independent-assurer` | Optional, usually blank |

Combined authorities and the Greater London Authority (GLA) are stored as councils. Their GSS code identifies them.

## Council subtype

A council's subtype is not stored. It is worked out from the first three characters of its GSS code, using
`Organisation.COUNCIL_SUBTYPES_BY_GSS_PREFIX` in `webcaf/webcaf/models.py`, which is the only place the mapping is kept.

| GSS prefix | Council subtype | Example |
|---|---|---|
| E06 | Unitary authority | E06000014 City of York |
| E07 | Non-metropolitan district | E07000110 Maidstone |
| E08 | Metropolitan district | E08000035 Leeds |
| E09 | London borough | E09000033 Westminster |
| E10 | County council | E10000016 Kent |
| E47 | Combined authority | E47000003 West Yorkshire |
| E61 | Greater London Authority | E61000001 Greater London Authority |

Every code in the official list has one of these prefixes, so every council has a subtype. The subtype is read-only: it
is shown in Django Admin (the organisation list and form) and on My organisation, and changes only when the GSS code
changes.

## Official council GSS codes

A council's GSS code must be in `webcaf/webcaf/data/council_gss_codes.csv`, the accepted ONS code list of English councils,
combined authorities and GLA. Any other code, including a code with an unsupported prefix (for example `E99000001`), an
unassigned code with a supported prefix (for example `E08000099`) or a code from outside England, is refused with
"<code> is not the GSS code of an English council, combined authority or the Greater London Authority in the ONS list". The rule is checked whenever an
organisation is saved, so it applies to Django Admin and imports alike. MHCLG and independent assurer organisations are
not checked.

The list has 333 codes: 332 from the ONS Open Geography Portal names-and-codes datasets (English codes only), plus GLA:

| ONS dataset | Codes | Count |
|---|---|---|
| `LAD_APR_2025_UK_NC_v2` (Local Authority Districts, April 2025) | E06, E07, E08, E09 | 63 + 164 + 36 + 33 |
| `CTY_DEC_2025_EN_NC` (Counties, December 2025) | E10 | 21 |
| `CAUTH_MAY_2025_EN_NC` (Combined Authorities, May 2025) | E47 | 15 |
| ONS Regional GDHI city regions (14 October 2021) | E61 | 1 |

The file's `source` column records the dataset for each code.

GLA's organisation code is `E61000001`, published as **Greater London Authority** in the ONS
[Regional gross disposable household income: city regions workbook](https://www.ons.gov.uk/file?uri=%2Feconomy%2Fregionalaccounts%2Fgrossdisposablehouseholdincome%2Fdatasets%2Fregionalgrossdisposablehouseholdincomebycombinedauthorityandcityregionsoftheuk%2Fcurrent%2Fregionalgrossdisposablehouseholdincomecityregions.xls)
(14 October 2021 release, Table 1). GLA is not part of the combined-authority names-and-codes dataset above and is retained
as a separate reference entry when refreshing those datasets. The London **regional** code `E12000007` remains invalid
for Council organisations, as does any unassigned `E61` code: the prefix derives the subtype but does not bypass the list.

### Updating the list

When ONS publishes new codes (usually each April, and after any local government reorganisation):

1. Download the new names-and-codes datasets from the ONS Open Geography Portal
   (`https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services`), keeping English (`E`) codes only.
2. Refresh the corresponding rows in `council_gss_codes.csv`, setting `source` to each dataset's name. Preserve GLA's
   separately sourced entry unless its official code changes.
3. Update the counts above and in `tests/test_models/test_organisation.py`.
4. Check existing councils: a council whose code is no longer on the list cannot be saved until its code is updated.

## Organisation identifier

Organisations have no generated reference. The organisation id (the database primary key) identifies an organisation
wherever an internal identifier is needed: in the Django Admin list and in the data export file name. The council
CSV import matches councils by GSS code, not by an `Organisation ID` or generated-reference column.

## CSV preview and import

The organisation CSV upload page offers **Preview only** and **Validate and import**. Both use the same whole-file
validation and planned-write permission checks. Type must be `Council` for councils, combined authorities and GLA.

- **Preview only** reports proposed creates, updates, unchanged rows, derived subtypes and existing councils absent
  from the file. It does not save organisations, allowed email domains, associations or history. Submitting without an
  action also defaults to preview.
- **Validate and import** explicitly performs the existing transactional import. Upload the approved file again after
  preview; validation and matching run again against current records. A preview does not reserve or approve a dataset.

For CS-868, preview the complete 333-row CS-459 draft including `Greater London Authority,E61000001,Council` and retain
the file identity, environment, proposed counts and evidence that records were unchanged. CS-459 owns final approval of
the dataset, domains and associations, the importing account and environment, and the actual import and reconciliation.

## Data export changes (CS-680)

`python manage.py export_data` writes one JSON file per organisation, for every organisation type, to
`organisations/<id>.json`, where `<id>` is the organisation id (the same value as `organisation_id` in the file). This is
the LG WebCAF export format; the file names of the inherited central-government WebCAF export do not apply. Compared
with the format before CS-680:

| What | Before | Now |
|---|---|---|
| File name | `organisations/<reference>.json`, using the generated 5-character reference | `organisations/<id>.json`, using the organisation id |
| `organisation_type` | One of the inherited central-government type labels, Council, Combined authority or Other | `Council`, `MHCLG` or `Independent assurer`, or `null` if no type is set |
| `parent_organisation_id`, `parent_organisation_name` | Present | Removed |

The other fields (`organisation_name`, `organisation_id`, `app_version`, `legacy_organisation_id`) are unchanged. The
contact name, email and role were never exported. The analysis data built from the export
(`webcaf/webcaf/utils/data_analysis.py`) no longer has the parent organisation fields.
