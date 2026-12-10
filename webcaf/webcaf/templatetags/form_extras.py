import re
from collections import namedtuple
from datetime import datetime
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from django import template
from django.forms import Form
from django.utils import timezone
from slugify import slugify

from webcaf.webcaf.caf.util import IndicatorStatusChecker
from webcaf.webcaf.models import (
    Assessment,
    Configuration,
    Review,
    Settings,
    System,
    Tip,
    UserProfile,
)
from webcaf.webcaf.utils.review import review_status_to_label
from webcaf.webcaf.utils.session import SessionUtil

register = template.Library()


@register.filter
def filter_fields(form, prefix):
    """
    Filter the fields of a form based on a specific prefix. This function retrieves all
    fields
    from the provided form whose names start with the given prefix and do not end with
    "_comment".

    :param form: The form instance containing the fields to filter.
    :type form: Any
    :param prefix: The prefix string used to filter the field names.
    :type prefix: str
    :return: A list of filtered fields that match the criteria.
    :rtype: list
    """
    return [field for field in form if field.name.startswith(prefix) and not field.name.endswith("_comment")]


@register.simple_tag
def get_comment_field(form, field_name, prefix: Optional[str] = None):
    """
    Retrieve a comment field from the given form based on the specified field name and
    choice.

    This function searches through the fields in the form for a field whose name
    matches the pattern of starting with the given field_name and ending with
    the specified choice and "_comment". If such a field exists, it returns the
    matching field. If no matching field is found, it returns None.

    :param form: The form object containing multiple fields.
    :type form: Iterable
    :param field_name: The base name of the field to search for. All matching
        fields should start with this base name.
    :type field_name: str
    :param prefix: The choice identifier to narrow down the field search. All
        matching fields should end with this choice followed by "_comment".
    :type prefix: str
    :return: The matched form field if found, otherwise None.
    :rtype: Optional[Any]
    """
    if prefix is None:
        suffix = "_comment"
    else:
        suffix = f"_{prefix}_comment"

    matched_fields = [field for field in form if field.name.startswith(field_name) and field.name.endswith(suffix)]
    if matched_fields:
        return matched_fields[0]
    return None


@register.simple_tag()
def get_outcome_details(assessment, outcome_id):
    """
    Retrieve outcome details for a specific outcome ID within an assessment.

    This function gathers details related to a specific outcome within the provided
    assessment based on the given outcome ID. It checks if the outcome section contains
    a confirmation and provides additional status information if the section exists.

    :param assessment: The assessment object containing multiple sections and outcomes.
    :type assessment: Assessment
    :param outcome_id: The unique identifier of the outcome for which details are
    retrieved.
    :type outcome_id: str
    :return: A dictionary containing the completion status and additional indicator
    statuses
        if the section exists; otherwise, an empty dictionary.
    :rtype: dict
    """
    outcome_details = {}
    section = assessment.get_section_by_outcome_id(outcome_id)
    # Confirmation is present in the data
    outcome_details["complete"] = (
        section.get("confirmation", {}).get("confirm_outcome") == "confirm"
        and section.get("confirmation", {}).get("confirm_outcome_confirm_comment") not in [None, ""]
        if section
        else False
    )

    return outcome_details | IndicatorStatusChecker.get_status_for_indicator(section) if section else {}


@register.simple_tag()
def is_outcome_partially_complete(assessment, outcome_id):
    """
    Check if a specific outcome within an assessment is partially complete.
    This is checked by verifying if the outcome section has a confirmation and if the
    confirmation comment is empty or None.
    :return: True if the outcome is partially complete, False otherwise.
    :rtype: bool
    """
    section = assessment.get_section_by_outcome_id(outcome_id)
    # Confirmation is present in the data
    return section and (
        section.get("confirmation", {}).get("confirm_outcome") == "confirm"
        and section.get("confirmation", {}).get("confirm_outcome_confirm_comment") in [None, ""]
    )


@register.simple_tag()
def get_assessment(request, status="draft"):
    """
    Fetches an assessment object based on the draft assessment ID stored in the
    session of the given request. If no draft assessment or assessment ID is
    present, returns None.

    :param status:
    :param request: The HTTP request object containing session data.
    :type request: HttpRequest
    :return: The assessment object retrieved from the database based on the
        draft assessment ID, or None if no valid assessment is found.
    :rtype: Assessment or None
    """
    return SessionUtil.get_current_assessment(request, status)


@register.simple_tag()
def is_final_objective(objective_id, assessment):
    """
    Determine if the given objective ID corresponds to the final objective.

    This function checks whether the provided `objetive_id` is the final ID
    in a predefined sequence of objective identifiers. It returns `True`
    if `objetive_id` is the final objective, and `False` otherwise.

    :param objetive_id: The identifier of the objective to check.
    :type objetive_id: str
    :return: A boolean value indicating whether the `objetive_id`
             corresponds to the final objective.
    :rtype: bool
    """

    objective_ids = [objective["code"] for objective in assessment.get_router().get_sections()]
    idx = objective_ids.index(objective_id)
    return idx == len(objective_ids) - 1


@register.simple_tag()
def next_objective(objective_id, assessment):
    """
    Retrieves the identifier for the next objective based on the current objective ID.
    The function
    uses a predefined list of objective IDs to determine the next item in sequence. If
    the current
    objective ID is the last in the list, None is returned.

    :param objetive_id: The current objective ID.
    :type objetive_id: str
    :return: The identifier for the next objective in sequence or None if the current
    objective ID
             is the last in the list.
    :rtype: str or None
    """
    objective_ids = [objective["code"] for objective in assessment.get_router().get_sections()]
    idx = objective_ids.index(objective_id)
    return objective_ids[idx + 1] if idx < len(objective_ids) - 1 else None


@register.simple_tag()
def is_objective_complete(assessment_id, objective_id):
    """
    Determines whether all outcomes associated with a specific objective in a given
    assessment
    have been completed. It evaluates the sections associated with the objective and
    checks
    if all the required outcomes have been confirmed as completed.

    :param assessment_id: ID of the assessment to be evaluated
    :type assessment_id: int
    :param objective_id: ID of the objective to check for completion
    :type objective_id: str
    :return: True if all outcomes of the objective are complete, False otherwise
    :rtype: bool
    """
    assessment = Assessment.objects.get(id=assessment_id)
    return assessment.is_objective_complete(objective_id)


@register.simple_tag()
def is_all_objectives_complete(assessment_id):
    """
    Determines if all objectives for a given assessment are complete.

    This function checks each objective defined in the configuration and confirms whether
    it is completed for a specified assessment (identified by its ID). If any objective is
    found incomplete, the function returns False. Otherwise, it returns True.

    :param assessment_id: The unique identifier of the assessment to be checked.
    :type assessment_id: int
    :return: Boolean indicating whether all objectives for the specified assessment
        are complete (True) or not (False).
    :rtype: bool
    """
    if assessment_id:
        return Assessment.objects.get(id=assessment_id).is_complete()

    return False


@register.filter
def get_display(instance: object, field_name: str):
    """Return the get_FOO_display value for a choices field"""
    method_name = f"get_{field_name}_display"
    if hasattr(instance, method_name):
        return getattr(instance, method_name)()
    return getattr(instance, field_name, "")


@register.filter
def split(value: str, delimiter: str = ","):
    """Split a string by the given delimiter (default: comma)."""
    if value:
        return [item.strip() for item in value.split(delimiter)]
    return []


@register.filter
def safe_id(value):
    """

    :param value:
    :return:
    """
    if not isinstance(value, str):
        value = str(value)
    return re.sub(r"[^a-zA-Z0-9_-]", "_", value)


@register.filter
def get_system_name_from_id(system_id: int):
    """
    takes the system id and returns the name
    """
    system = System.objects.get(id=system_id)
    return system.name


@register.simple_tag()
def get_tag_for_status(status: str) -> str:
    """Function to retrieve a color code based on the given status.

    :param status: A string indicating the current status.
    :return: A string representing the color code for the status.
    """
    if status == "Achieved":
        return "green"
    elif status == "Partially achieved":
        return "yellow"
    elif status == "Not met":
        return "grey"
    else:
        return "red"


@register.simple_tag()
def get_review_tag_for_status(status: str) -> str:
    """Function to retrieve a color code based on the given status.

    :param status: A string indicating the current status.
    :return: A string representing the color code for the status.
    """
    if status in ["to_do"]:
        return "blue"
    elif status in ["in_progress"]:
        return "yellow"
    elif status in ["completed", "approved"]:
        return "green"
    else:
        return "red"


@register.simple_tag()
def get_action_name(status: str) -> str:
    """Function to retrieve the action name based on the given status.
    :param status: A string indicating the current status.
    :return: A string representing the action name for the status.
    """
    if status in ["to_do"]:
        return "Start"
    elif status in ["in_progress", "rejected"]:
        return "Continue"
    elif status in ["completed", "review", "approved"]:
        return "View"
    else:
        return "View"


@register.simple_tag()
def get_review_count(user_profile: UserProfile) -> int:
    """
    Fetches the count of reviews for a specific user's organisation based on the current
    assessment period defined in the system's default configuration. This function
    performs
    a query to count the reviews associated with the user's organisation and the currently
    active assessment period.

    :param user_profile: The user profile object containing information about the user's
        organisation. Must be an instance of `UserProfile`.
    :return: The count of reviews related to the organisation of the given user profile,
        based on the current assessment period.
    :rtype: int
    """
    objects_filter = Review.objects.filter(
        assessment__status__in=["submitted"],
        assessment__system__organisation=user_profile.organisation,
    )
    if Settings.get_instance().filter_previous_assessments:
        objects_filter = objects_filter.filter(
            assessment__assessment_period=Configuration.objects.get_default_config().get_current_assessment_period(),
        )
    return objects_filter.count()


@register.simple_tag()
def get_tip_count(user_profile: UserProfile) -> int:
    """
    Retrieve the total count of tips associated with a user's organization that meet
    specific criteria.

    This function calculates the number of tips linked to reviews falling under
    assessments that are
    submitted and belong to the organization of the provided user profile.
    Additionally, it excludes
    reviews that have not been finalized based on the presence of relevant finalization
    data.
    This function performs a query to count the reviews associated with the user's
    organisation and the currently
    active assessment period.

    :param user_profile: The user profile used to determine the organization context
    for filtering reviews.
    :type user_profile: UserProfile
    :return: The count of tips meeting the specified criteria.
    :rtype: int
    """
    objects_filter = Tip.objects.filter(
        review__assessment__status__in=["submitted"],
        review__assessment__system__organisation=user_profile.organisation,
    )
    if Settings.get_instance().filter_previous_assessments:
        objects_filter = objects_filter.filter(
            review__assessment__assessment_period=Configuration.objects.get_default_config().get_current_assessment_period(),
        )
    return objects_filter.exclude(review__review_data__review_finalised__review_finalised_at=None).count()


@register.simple_tag()
def get_when_the_status_changed(assessment: Assessment, indicator_id: str, status: str) -> Assessment | None:
    return IndicatorStatusChecker.get_when_the_status_changed(assessment, indicator_id, status)


@register.simple_tag()
def indicator_min_profile_requirement_met(
    assessment: Assessment, principal_id: str, indicator_id: str, status: str, return_min_required_status: bool = False
) -> str | tuple[str, str]:
    """
    Get the minimum profile requirement status for an indicator in an assessment.
    if return_min_required_status is false, then return Yes or Not met as the response
    else return a tuple
    with (Yes or Not met, min required status) as the response.
    :param assessment: The assessment object containing the indicator's profile
    requirements (through the CAF spec)
    :param principal_id: The ID of the principal associated with the indicator
    :param indicator_id: The ID of the indicator to retrieve the minimum profile
    requirement for
    :param status: The current status of the indicator
    :param return_min_required_status: Whether to return the minimum required status
    along with the Yes/Not met response
    :return: The minimum profile requirement status as a string (Yes or Not met) or a
    tuple with (Yes or Not met, min required status)
    """
    return IndicatorStatusChecker.indicator_min_profile_requirement_met(
        assessment, principal_id, indicator_id, status, return_min_required_status
    )


@register.simple_tag()
def is_duplicate_questions_present(form: Form) -> bool:
    """Determines whether any question fields in the provided form are labeled as
    identical to others.

    :param form: The Django form instance to check.
    :return: True if any question fields have a label suffix indicating they are
    identical to another field, False otherwise.
    """
    for field_name, field in form.fields.items():
        if field.label_suffix and field.label_suffix.startswith("identical to"):
            return True
    return False


@register.simple_tag
def generate_assessment_progress_indicators(assessment: Assessment, principle_question: str = "") -> dict[str, Any]:
    """
    Returns a dict of figures calculated to show caf assessment progress calucluated
    using the
    caf and the saved assessment

    :param assessment: The assessment model contianing the data for the current
    assessment being completed
    :type assessment: Assessment
    :param principle_question: This is the question code of the principle for the page
    the user is currently
        on, e.g. B1.a
    :type principle_question: str
    """
    from webcaf.webcaf.frameworks import routers

    progress_dict: dict[str, Any] = {}
    router = routers[assessment.framework]
    sections = router.get_sections()

    if principle_question:
        section = principle_question[0]
        section_detail = next((s for s in sections if s["code"] == section))
        principle = principle_question.split(".")[0]
        question_number = principle[1:]
        progress_dict["question_number"] = question_number
        progress_dict["principles_in_section"] = len(section_detail.get("principles", []))
        progress_dict["principle"] = principle
        progress_dict["principle_name"] = section_detail["principles"][principle]["title"]

    outcomes_from_spec = [k for s in sections for p in s["principles"].values() for k in p["outcomes"]]
    # calculate the number of completed outcomes across the whole assessment, this is
    # indicative of
    # having completed a previous indicator page and confirming its completion
    confirmed_in_assessment = [
        p
        for p in assessment.assessments_data
        if assessment.assessments_data[p].get("confirmation", {}).get("confirm_outcome") == "confirm"
        and assessment.assessments_data[p].get("confirmation", {}).get("confirm_outcome_confirm_comment")
        not in [None, ""]
    ]

    # Filter out genuine outcomes from the spec that are confirmed in the assessment,
    # this is indicative of having completed a previous indicator page and confirming
    # its completion
    completed_outcomes = sum(1 for x in confirmed_in_assessment if x in outcomes_from_spec)
    # calculate the number of total outcomes across the whole caf
    total_outcomes = len(outcomes_from_spec)
    progress_dict["percentage"] = int((completed_outcomes / total_outcomes) * 100)

    return progress_dict


OutcomeAnswers = namedtuple("OutcomeAnswers", ["answers", "confirm_comment", "total_questions"])
Answer = namedtuple("Answer", ["idx", "answer", "comment", "indicator_txt"])
QuestionCategory = namedtuple("QuestionCategory", ["category", "label"])


@register.simple_tag
def get_answers(
    assessment: Assessment, outcome: dict[str, Any], category: Literal["achieved", "partially-achieved", "not-achieved"]
) -> OutcomeAnswers:
    """
    Retrieve and process indicator answers for a given assessment outcome and category.

    This function identifies and processes answers related to a specified category
    ('achieved', 'partially-achieved', 'not-achieved') from the assessments data stored
    in the given assessment. It filters relevant indicators, retrieves descriptions and
    optional comments linked to those indicators, and computes the total number of
    questions for the provided category.

    :param assessment: The assessment object containing assessment data.
    :type assessment: Assessment
    :param outcome: A dictionary containing the assessment outcome details, including
        outcome code and indicator information.
    :type outcome: dict[str, Any]
    :param category: The category of indicators to process, limited to 'achieved',
        'partially-achieved', or 'not-achieved'.
    :type category: Literal['achieved', 'partially-achieved', 'not-achieved']
    :return: An OutcomeAnswers object containing the processed list of answers, the
        outcome confirmation comment, and the total questions count for the category.
    :rtype: OutcomeAnswers
    """
    indicators_ = assessment.assessments_data[outcome["code"]]["indicators"]
    category_answers = [i for i in indicators_ if i.startswith(category) and not i.endswith("comment")]
    ticked_answers = []
    total_questions = 0
    for idx, answer in enumerate(category_answers, start=1):
        if indicators_[answer]:
            indicator_txt = outcome["indicators"][category][answer.replace(f"{category}_", "")]["description"]
            # We do indicators_.get(f"{answer}_comment","") as we do not have
            # comments for not-achieved indicators
            ticked_answers.append(Answer(idx, answer, indicators_.get(f"{answer}_comment", ""), indicator_txt))
        total_questions += 1
    return OutcomeAnswers(
        ticked_answers,
        assessment.assessments_data[outcome["code"]]["confirmation"]["confirm_outcome_confirm_comment"],
        total_questions=total_questions,
    )


@register.simple_tag
def is_historical_assessments_enabled(current_profile) -> bool:
    """
    Check if the historical assessments feature is enabled in the system settings.

    This function retrieves the current system settings and checks the value of
    the 'filter_previous_assessments' attribute. It returns True if the feature
    is enabled, and False otherwise.

    :return: A boolean indicating whether historical assessments are enabled.
    :rtype: bool
    """
    return Settings.get_instance().filter_previous_assessments


@register.simple_tag
def get_question_categories() -> list[QuestionCategory]:
    """
    Generates a list of question categories as tuples containing a category identifier
    and its corresponding human-readable name.

    :return: A list of tuples representing question categories with their identifiers
        and human-readable names.
    :rtype: list[QuestionCategory]
    """
    return [
        QuestionCategory("achieved", "Achieved"),
        QuestionCategory("partially-achieved", "Partially achieved"),
        QuestionCategory("not-achieved", "Not achieved"),
    ]


@register.filter()
def get_role_display(role_key: str):
    """
    Convert the role key to a display name
    :param role_key:
    :return:
    """
    return UserProfile.get_role_label(role_key)


@register.simple_tag()
def format_with_breaks(text_chunk: str):
    """
    Break the text into lines and return them.
    the return value is not safe to render directly in template as it is user input data.
    Should always be used with safe output.
    :param text_chunk:
    :return:
    """
    if not text_chunk:
        return
    for section in text_chunk.split("\n"):
        if section.strip():
            yield section.strip()


@register.filter
def status_to_label(status):
    """
    Utility function to convert keys to labels
    :param status:
    :return:
    """
    return review_status_to_label(status)


@register.filter
def filter_empty(list_: list[dict[str, Any]]):
    """
    Filter out any empty items from the list
    :param list_:
    :return:
    """
    return list(filter(lambda x: x, list_))


@register.filter
def parse_date(date_str: str):
    """
    Parse a date string in the format 'DD/MM/YYYY' and return a datetime object
    :param date_str:
    :return:
    """
    return datetime.strptime(date_str, "%d/%m/%Y")


@register.simple_tag()
def should_display_cutoff():
    """
    Determine if the cutoff date should be displayed based on the current date
    :return: True if the cutoff date should be displayed, False otherwise
    """
    current_config = Configuration.objects.get_default_config()
    if display_until := current_config.get_banner_display_until():
        # The value of display_until is always in local time
        cutoff_time = datetime.strptime(display_until, "%d %B %Y %I:%M%p").replace(tzinfo=ZoneInfo("Europe/London"))
        london_now = timezone.now().astimezone(ZoneInfo("Europe/London"))
        return london_now <= cutoff_time
    return False


@register.filter
def startswith(value, prefix):
    """
    Check if a value starts with a given prefix
    :param value: The value to check
    :param prefix: The prefix to check for
    :return: True if the value starts with the prefix, False otherwise
    """
    if value is None:
        return False
    return str(value).startswith(prefix)


@register.filter
def remove_prefix(value, prefix):
    """
    Remove a prefix from a value if it exists
    :param value: The value to remove the prefix from
    :param prefix: The prefix to remove
    :return: The value with the prefix removed, or the original value if the prefix
    does not exist
    """
    if value is None:
        return value

    value = str(value)
    if value.startswith(prefix):
        return value[len(prefix) :]
    return value


@register.simple_tag
def caf_slug(code: str, title: str) -> str:
    """
    Generate a slug for a CAF objective or principle
    :param code: The code of the objective or principle
    :param title: The title of the objective or principle
    :return: The slug for the objective or principle
    """
    # Do not slugify the objective codes B and D as the target urls do not follow the
    # same pattern
    if code in ["B", "D"]:
        return slugify(f"{code}")
    return slugify(f"{code} {title}")


@register.filter
def sort_fields(fields):
    """
    Sort a list of form fields based on index values
    This function expects the widgets to have a special
    attribute named 'idx' which represents the position
    of the element
    :param fields: The list of form fields to sort
    :return: The sorted list of form fields
    """

    def sort_key(field):
        return field.field.widget.attrs.get("idx", "9999") if field.field.widget else "9999"

    return sorted(fields, key=sort_key, reverse=False)


@register.simple_tag
def is_previous_assessments_present(user_profile: UserProfile) -> bool:
    """
    Pass in the current user profile
    :param user_profile:
    :return:
    """
    if user_profile and user_profile.organisation:
        return Assessment.is_previous_assessments_present(user_profile.organisation)
    return False
