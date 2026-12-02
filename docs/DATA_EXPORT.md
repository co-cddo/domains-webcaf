# Data export

The [`export_data` management command](../webcaf/webcaf/management/commands/export_data.py) writes analytics JSON
to the bucket configured by `AWS_STORAGE_BUCKET_NAME`. Running it uploads real application data; confirm the target
environment, bucket and AWS permissions before use.

This guide describes the organisation, system, assessment and review payloads produced by
[`data_analysis.py`](../webcaf/webcaf/utils/data_analysis.py). The command also exports CAF definitions and Targeted
Improvement Plans; their payloads are defined by `transform_definition()` and `Command.export_tips()` respectively.
This is an export format, not a database schema or an import format.

## Files and identifiers

- `organisations/<organisation_id>.json`
- `systems/<system_reference>.json`
- `assessments/<period>/<assessment_reference>.json`
- `reviews/<period>/<assessment_reference>.json`

Periods use hyphens in paths, for example `26/27` becomes `26-27`. The review filename uses the **assessment's**
reference, not a review reference. Re-exporting writes to the same S3 object keys.

Payload `organisation_id`, `system_id` and `assessment_id` values are numeric database IDs, not the references used
in system, assessment and review filenames. A review payload links to its assessment through `assessment_id` and
does not contain `review_id`. Organisation references and parent organisation fields are no longer exported.

Every payload described below includes `app_version`, currently `"webcaf-2"`; this is an export marker rather than
the deployed release version. The transforms preserve supplied values rather than enforcing a JSON schema. Types
and defaults below describe the current command and normal stored data; historical data may differ.

## JSON nesting

Arrays below are embedded in their parent JSON object, not separate tables. `outcome_id` and `indicator_id` are
CAF codes scoped to their containing document, not globally unique database keys.

```mermaid
flowchart TD
    Assessment["Assessment JSON"] --> AssessmentDetails["assessment_details object"]
    Assessment --> AssessmentMetadata["metadata object"]
    Assessment --> AssessmentOutcomes["outcomes array"]
    AssessmentOutcomes --> AssessmentIndicators["indicators array"]
    AssessmentOutcomes --> Questions["supplementary_questions array"]

    Review["Review JSON"] --> ReviewDetails["review_details object"]
    Review --> ReviewMetadata["metadata object"]
    Review --> ReviewOutcomes["outcomes array"]
    ReviewOutcomes --> ReviewIndicators["indicators array"]
    ReviewOutcomes --> Recommendations["recommendations array"]
    Review --> Commentary["review_commentary object"]
    Commentary --> ObjectiveCommentary["objective_level array"]
    Commentary --> OverallCommentary["overall object"]
```

## Organisation

`transform_organisation()` returns a flat object:

- `organisation_name`: display name (string).
- `organisation_id`: database ID (number).
- `app_version`: export marker (string).
- `organisation_type`: display label, such as `Council`, rather than the stored choice key.
- `legacy_organisation_id`: currently `null`.

Council GSS codes and derived council subtypes are not included in this payload. See
[Organisation types](ORGANISATION_TYPES.md) for the model classification rules.

## System

`transform_system()` returns a flat object:

- `system_name`: display name (string).
- `system_id`, `organisation_id`: database IDs (numbers).
- `app_version`: export marker (string).
- `system_type`: stored choice value, or `null`.
- `hosting_type`, `system_owner`: first stored selection, or `null`.
- `corporate_services`: list of stored selections, or `null` when empty.
- `last_assessed`: stored choice value, or `null`; this is not an assessment date.
- `legacy_system_id`: currently `null`.

## Assessment

`transform_assessment()` returns these top-level fields:

- `app_version`: export marker (string).
- `organisation_id`, `system_id`, `assessment_id`: database IDs (numbers).
- `assessment_details`: object containing `caf_version` (currently `"3.2"` or `"4.0"`), `caf_description`,
  `government_caf_profile` (capitalised label), `review_type` (stored choice value) and `assessment_period`.
- `metadata`: object containing `last_updated`, `created` and `completed`. The command stringifies update and
  creation timestamps; `completed` is the first recorded submission timestamp, or `""` if none exists. Calling the
  transform without these metadata inputs produces `null` values instead.
- `outcomes`: array with one entry per outcome present in the stored assessment data.

Each outcome contains:

- `outcome_id`: CAF outcome code, for example `A1.a`.
- `outcome_status`, `outcome_status_message`, `outcome_confirm_comment`: stored confirmation strings, defaulting
  to `""` when absent.
- `outcome_profile_met`, `outcome_min_profile_requirement`: calculated profile result and minimum requirement.
- `indicators`: array of indicator objects.
- `supplementary_questions`: stored supplementary question data, defaulting to an empty array.

Each indicator contains `indicator_id`, `indicator_category`, `value` and `comment`. Category and ID come from a
stored key such as `achieved_A1.a.1`. Assessment indicator values are preserved without boolean coercion; missing
comments default to `""`.

## Review

`transform_review()` processes the stored A-D objective sections. Its top-level fields are:

- `app_version`: export marker (string).
- `assessment_id`: associated assessment's database ID (number).
- `review_details`: object containing `review_period`, `company_name`, `review_method` and
  `quality_self_assessment`. The period is the stored IAR period object; when absent it defaults to
  `{"end_date": null, "start_date": null}`. The other fields default to `null`.
- `metadata`: object containing `review_last_updated`, `review_created`, `review_completed` and `review_finalised`.
  The command stringifies update and creation timestamps. Completion and finalisation values come from stored
  review data and default to `null`.
- `outcomes`: array with one entry per outcome present in the supplied objective sections.
- `review_commentary`: object with an `objective_level` array and an `overall` object. Each objective entry contains
  `objective_code` (for example `A`), `areas_for_improvement` and `areas_of_good_practice`. The overall object contains
  the same two commentary fields. Missing commentary values default to `null`.

Each review outcome contains:

- `outcome_id`: CAF outcome code.
- `review_decision`: label-mapped decision (`Achieved`, `Not achieved`, `Partially achieved` or `N/A`); unrecognised
  stored values map to `null`.
- `outcome_min_profile_requirement`, `review_profile_met`: calculated profile requirement and result.
- `review_comment`: stored comment, defaulting to `""`.
- `indicators`: array of objects containing `indicator_id`, `category`, `value` and `comment`. Unlike assessment
  indicators, review indicator values are booleans: case-insensitive `"yes"` becomes `true`; other strings become
  `false`.
- `recommendations`: array of recommendation objects described below.

Each recommendation contains:

- `recommendation_id`: outcome-derived ID plus a one-based position, for example `REC-A1A1`. It is scoped to this
  outcome and review, not globally unique, and can change if recommendations are reordered.
- `recommendation_text`, `risk_text`: stored recommendation text and risk title, defaulting to `null`.
- `priority_recommendation`: `false` when the profile result is `Met`, `true` for other non-empty profile results,
  and `""` when there is no profile result. Consumers must handle this boolean-or-string field.

For assessment and review profile evaluation, a callback result of `Yes` is normalised to `Met`. A status of `N/A`
or no callback result produces `""` for both the profile result and minimum requirement.

## Maintaining the format

Keep this guide aligned with the transforms and the command that supplies their inputs. JSON `null`, `""` and empty
arrays are distinct values; do not silently normalise them when consuming an export.

Existing coverage is in [transform tests](../tests/test_utils/test_transformer.py) and
[export command tests](../tests/test_data_export_command.py). When changing a payload, update the relevant tests
and coordinate changes with analytics consumers.
