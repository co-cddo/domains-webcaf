from datetime import date
from enum import StrEnum
from typing import Any

from django import forms
from django.core.validators import MaxLengthValidator
from django.forms import BooleanField, CharField, ChoiceField, ModelForm

from webcaf.webcaf.forms.factory import WordCountValidator
from webcaf.webcaf.models import RecommendationAction, Tip


class RecommendationActionChoices(StrEnum):
    """
    List of possible actions to perform upon
    the submission of the RecommendationActionForm
    """

    VALIDATE_AND_BACK_TO_ANSWERS = "validate_and_back_to_answers"
    VALIDATE_AND_BACK_TO_SUMMARY = "validate_and_back_to_summary"
    VALIDATE_AND_NEXT_RECOMMENDATION = "validate_and_next_recommendation"
    SAVE_AND_BACK_TO_SUMMARY = "save_and_back_to_summary"
    SAVE_AND_NEXT_RECOMMENDATION = "save_and_next_recommendation"


class RecommendationActionForm(forms.ModelForm):
    """
    Manages the structure and validation of a recommendation action form used for capturing
    user input regarding actions planned or taken based on a recommendation.

    This class serves as a Django ModelForm for handling data related to recommendations,
    validating input fields, and preparing the data to be saved into the database. It also
    ensures that the required constraints for specific conditions are adhered to. The form
    supports scenarios including planning actions, providing target dates, and detailing
    unplanned actions.

    :ivar PLANNED_ACTION_REQUIRED_FIELDS: A mapping of fields required when an action is
        planned and their corresponding error messages.
    :type PLANNED_ACTION_REQUIRED_FIELDS: dict[str, str]
    :ivar TARGET_DATE_FIELDS: A mapping of the target date part fields to the name of
        the date part used in the error messages.
    :type TARGET_DATE_FIELDS: dict[str, str]
    :ivar PLANNED_ACTION_DETAIL_FIELDS: A tuple defining fields required for detailing
        planned actions when recommendation actions are set as planned.
    :type PLANNED_ACTION_DETAIL_FIELDS: tuple[str]
    :ivar recommendation_id: A required field for capturing the recommendation identifier.
    :type recommendation_id: CharField
    :ivar recommendation_category: A required field for capturing the category of the
        recommendation.
    :type recommendation_category: CharField
    :ivar recommendation_actioned: An optional choice field to determine whether an
        action will be added for a recommendation.
    :type recommendation_actioned: ChoiceField
    :ivar action_owner: An optional field specifying the owner of the planned action.
    :type action_owner: CharField
    :ivar resources_available: An optional choice field indicating the availability of
        resources for the action.
    :type resources_available: ChoiceField
    :ivar budget_available: An optional choice field indicating whether a budget is
        approved to deliver the action.
    :type budget_available: ChoiceField
    :ivar action_taken_description: An optional text field for describing the action to
        be taken, with a limit of 1500 words as default.
    :type action_taken_description: CharField
    :ivar target_date_provided: An optional choice field specifying whether a target date
        is provided for the planned action.
    :type target_date_provided: ChoiceField
    :ivar target_day_day: An optional field for the day component of the target date,
        ranging from 1 to 31. Cleaned to an integer.
    :type target_day_day: CharField
    :ivar target_day_month: An optional field for the month component of the target date,
        ranging from 1 to 12. Cleaned to an integer.
    :type target_day_month: CharField
    :ivar target_day_year: An optional field for the year component of the target date,
        constrained between 2026 and 2100. Cleaned to an integer.
    :type target_day_year: CharField
    :ivar target_date_unavailable_reason: An optional text field for providing a reason
        when no target date is available, with a maximum of 1500 words as default.
    :type target_date_unavailable_reason: CharField
    :ivar action_not_planned_reason: An optional text field specific to scenarios where
        no action is planned, with a word limit of 1500 as default.
    :type action_not_planned_reason: CharField
    """

    PLANNED_ACTION_REQUIRED_FIELDS = {
        "action_taken_description": "Enter the action you will take",
        "action_owner": "Enter who owns this action",
        "resources_available": "Select if the resources are available to deliver this action",
        "budget_available": "Select if the budget is approved to deliver this action",
        "target_date_provided": "Select yes if you can provide an estimated target completion date",
    }
    TARGET_DATE_LABEL = "Estimated target completion date"
    TARGET_DATE_FIELDS = {
        "target_day_day": "day",
        "target_day_month": "month",
        "target_day_year": "year",
    }
    TARGET_DATE_MIN_YEAR = 2026
    TARGET_DATE_MAX_YEAR = 2100
    PLANNED_ACTION_DETAIL_FIELDS = (
        "target_date_provided",
        "target_day_day",
        "target_day_month",
        "target_day_year",
        "target_date_unavailable_reason",
        "resources_available",
        "budget_available",
        "action_taken_description",
        "action_owner",
    )

    # The main required field to continue with the form processing
    recommendation_id = CharField(required=True)
    recommendation_category = CharField(required=True)
    submit_action = ChoiceField(
        required=True,
        choices=(
            (RecommendationActionChoices.VALIDATE_AND_BACK_TO_ANSWERS, "Back to answers"),
            (RecommendationActionChoices.VALIDATE_AND_BACK_TO_SUMMARY, "Back to summary"),
            (RecommendationActionChoices.VALIDATE_AND_NEXT_RECOMMENDATION, "Next recommendation"),
            # Non-validating options
            (RecommendationActionChoices.SAVE_AND_BACK_TO_SUMMARY, "Back to summary"),
            (RecommendationActionChoices.SAVE_AND_NEXT_RECOMMENDATION, "Next recommendation"),
        ),
        widget=forms.RadioSelect,
        label="Action to perform",
    )

    # Path to decide if this is actioned or not
    recommendation_actioned = ChoiceField(
        required=True,
        choices=[("action_planned", "Yes"), ("action_not_planned", "No")],
        label="Will you add an action for this recommendation",
        error_messages={"required": "Select yes if you will add an action for this recommendation"},
    )

    # If action planed we need the following
    action_owner = CharField(required=False, label="Who owns this action")
    resources_available = ChoiceField(
        required=False,
        choices=[("yes", "Yes"), ("no", "No"), ("unknown", "Unknown")],
        label="Are the resources available to deliver this action",
    )
    budget_available = ChoiceField(
        required=False,
        choices=[("yes", "Yes"), ("no", "No"), ("unknown", "Unknown")],
        label="Is the budget approved to deliver this action",
    )
    action_taken_description = CharField(
        required=False,
        validators=[],
        widget=forms.Textarea(
            attrs={
                "rows": 10,
                "cols": 40,
            }
        ),
        label="What action will you take",
    )

    # Action completion target date information
    target_date_provided = ChoiceField(
        required=False,
        choices=(
            ("yes", "Yes"),
            ("no", "No"),
        ),
        widget=forms.RadioSelect,
    )
    target_day_day = CharField(required=False, label="Estimated target Day")
    target_day_month = CharField(required=False, label="Estimated target Month")
    target_day_year = CharField(required=False, label="Estimated target Year")
    target_date_unavailable_reason = CharField(
        required=False,
        validators=[],
        widget=forms.Textarea(
            attrs={
                "rows": 10,
                "cols": 40,
            }
        ),
        label="Reason for target date unavailability",
    )

    # If action is not planned, we need this field
    action_not_planned_reason = CharField(
        required=False,
        validators=[],
        label="Reason for not planning an action",
        widget=forms.Textarea(
            attrs={
                "rows": 10,
                "cols": 40,
            }
        ),
    )

    def __init__(self, *args, max_words_main: int = 1500, max_words_other: int = 1000, **kwargs):
        """
        Initializes the class and configures word count validation for specific fields.

        :param args: Positional arguments passed to the superclass initializer.
        :param max_words_main: Maximum word limit for main fields. Default is 1500.
        :param max_words_other: Maximum word limit for secondary fields. Default is 1000.
        :param kwargs: Keyword arguments passed to the superclass initializer.
        """
        super().__init__(*args, **kwargs)
        for field_name, max_words in [
            ("action_not_planned_reason", max_words_main),
            ("target_date_unavailable_reason", max_words_other),
            ("action_taken_description", max_words_main),
        ]:
            field = self.fields[field_name]
            field.validators.append(WordCountValidator(max_words))
            field.widget.attrs["max_words"] = max_words
        self.order_fields(
            [
                "recommendation_actioned",
                "action_not_planned_reason",
                "action_taken_description",
                "action_owner",
                "resources_available",
                "budget_available",
                "target_date_provided",
                *self.TARGET_DATE_FIELDS,
                "target_date_unavailable_reason",
            ]
        )
        self.target_date_error_fields: set[str] = set()

    class Meta:
        model = Tip
        fields: list[str] = []

    def save(self, commit: bool = True) -> Tip:
        """
        Saves the current state of the instance with necessary modifications based on
        the review status of the recommendation. If the recommendation has not been
        reviewed, it resets the associated recommendation action with the provided
        recommendation ID. If reviewed, it creates and sets a new recommendation action
        with relevant details provided in the cleaned data.

        :param commit: Specifies whether the changes should be committed to the database.
                       If True, saves the instance to the database. Default is True.
        :type commit: bool

        :return: The saved instance after applying the changes and validating the data.
        :rtype: Tip
        """
        action = RecommendationAction(
            # We will only set the recommendation_reviewed to yes if the submit_action is one of the validate options
            recommendation_reviewed=(
                "yes"
                if self.cleaned_data["submit_action"]
                in {
                    RecommendationActionChoices.VALIDATE_AND_NEXT_RECOMMENDATION,
                    RecommendationActionChoices.VALIDATE_AND_BACK_TO_ANSWERS,
                    RecommendationActionChoices.VALIDATE_AND_BACK_TO_SUMMARY,
                }
                else "no"
            ),
            recommendation_category=self.cleaned_data["recommendation_category"],
            action_type=self.cleaned_data.get("recommendation_actioned"),
            recommendation_id=self.cleaned_data["recommendation_id"],
            action_details=self._build_action_details(),
            actioned_by=self.cleaned_data["actioned_by"],
            actioned_time=self.cleaned_data.get("actioned_time", ""),
        )
        self.instance.set_recommendation_action(action=action)
        return super().save(commit)

    def _build_action_details(self) -> dict[str, Any]:
        if self.cleaned_data.get("recommendation_actioned", "") in ["action_not_planned"]:
            # Only populate the action_not_planned_reason if we have chosen action_not_planned
            # otherwise store all available information from the screen
            return {"action_not_planned_reason": self.cleaned_data.get("action_not_planned_reason")}
        details = {field: self.cleaned_data.get(field) for field in self.PLANNED_ACTION_DETAIL_FIELDS}
        raw_target_date = self._extract_raw_target_date(details)
        return {**details, **self._parse_target_date_parts(raw_target_date)}

    def clean(self) -> dict[str, Any] | None:
        """
        Cleans the form data and validates specific fields based on custom logic. This method overrides the
        base `clean` method to provide additional validation rules for specific fields in the form. If the
        data passes all validation, the cleaned data is returned. If there are validation errors, they are
        added to the form errors.

        :return: Cleaned form data as a dictionary if validation passes, or None if data does not meet
            validation criteria or contains errors.
        :rtype: dict[str, Any] | None
        """
        cleaned_data = super().clean()
        if cleaned_data:
            # Skip detailed validation if the hidden fields are missing or the submit action is
            # SAVE_AND_NEXT_RECOMMENDATION or SAVE_AND_BACK_TO_SUMMARY
            if "recommendation_category" not in cleaned_data or cleaned_data.get("submit_action") in (
                RecommendationActionChoices.SAVE_AND_NEXT_RECOMMENDATION,
                RecommendationActionChoices.SAVE_AND_BACK_TO_SUMMARY,
            ):
                return cleaned_data

            recommendation_actioned = cleaned_data.get("recommendation_actioned")
            if recommendation_actioned == "action_not_planned":
                if cleaned_data["recommendation_category"] == "priority":
                    # Only need a reason for priority recommendations
                    self._require(cleaned_data, "action_not_planned_reason", "Explain why you will not add an action")
            elif recommendation_actioned == "action_planned":
                self._validate_action_planned(cleaned_data)

        return cleaned_data

    def _validate_action_planned(self, cleaned_data: dict[str, Any]) -> None:
        for field, message in self.PLANNED_ACTION_REQUIRED_FIELDS.items():
            self._require(cleaned_data, field, message)

        is_target_date_provided = cleaned_data.get("target_date_provided")
        if is_target_date_provided == "yes":
            raw_target_date = self._extract_raw_target_date(cleaned_data)
            self._validate_target_date(raw_target_date)
        elif is_target_date_provided == "no":
            # Only need a reason for priority recommendations
            if cleaned_data["recommendation_category"] == "priority":
                self._require(
                    cleaned_data,
                    "target_date_unavailable_reason",
                    "Explain why you cannot provide a target date",
                )

    def _extract_raw_target_date(self, data: dict[str, Any]) -> dict[str, str]:
        return {field: str(data.get(field) or "").strip() for field in self.TARGET_DATE_FIELDS}

    @staticmethod
    def _parse_target_date_parts(raw_target_date: dict[str, str]) -> dict[str, int | None]:
        """
        Converts the raw target date part values to integers, using None for any
        value that is missing or not a whole number.
        """
        return {field: int(value) if value.isdigit() else None for field, value in raw_target_date.items()}

    def _validate_target_date(self, raw: dict[str, str]) -> None:
        """
        Validates the estimated target completion date following the GOV.UK date input
        pattern. Only one error is shown for the date, and it is added to the first date
        part with a problem so the error summary links to it. All the date parts with a
        problem are recorded in target_date_error_fields so they can be highlighted.
        """
        missing = [field for field, value in raw.items() if not value]

        if len(missing) == len(self.TARGET_DATE_FIELDS):
            self._add_target_date_error(missing, f"Enter the {self.TARGET_DATE_LABEL.lower()}")
            return
        if missing:
            missing_names = " and ".join(self.TARGET_DATE_FIELDS[field] for field in missing)
            self._add_target_date_error(missing, f"{self.TARGET_DATE_LABEL} must include a {missing_names}")
            return

        day, month, year = self._parse_target_date_parts(raw).values()
        if year is not None and len(raw["target_day_year"]) != 4:
            self._add_target_date_error(["target_day_year"], "Year must include 4 numbers")
            return
        try:
            date(year, month, day)  # type: ignore [arg-type]
        except (TypeError, ValueError):
            self._add_target_date_error(list(self.TARGET_DATE_FIELDS), f"{self.TARGET_DATE_LABEL} must be a real date")
            return
        if not self.TARGET_DATE_MIN_YEAR <= year <= self.TARGET_DATE_MAX_YEAR:  # type: ignore [operator]
            self._add_target_date_error(
                ["target_day_year"],
                f"{self.TARGET_DATE_LABEL} must be between {self.TARGET_DATE_MIN_YEAR} and {self.TARGET_DATE_MAX_YEAR}",
            )

    def _add_target_date_error(self, fields: list[str], message: str) -> None:
        self.target_date_error_fields.update(fields)
        self.add_error(fields[0], message)

    def _require(self, cleaned_data: dict[str, Any], field: str, message: str) -> None:
        """
        Checks if a specific field exists in the provided dictionary. If the field is
        missing or has a falsy value, an error message is added for the field.

        :param cleaned_data: The dictionary containing data to validate.
        :param field: The key in the dictionary to check for a valid value.
        :param message: The error message to associate with the field if validation fails.
        :return: None
        """
        if field not in self.errors and not cleaned_data.get(field):
            self.add_error(field, message)


class TipReviewAnswersForm(ModelForm):
    """
    Handles the form functionality for reviewing and confirming answers within a TIP.

    This class is responsible for creating and managing a form that allows users to either confirm the
    information within a TIP or return to the summary page if the information cannot be confirmed.

    :ivar submit_action: A field that represents the user's action to confirm or return to the summary.
    :type submit_action: ChoiceField
    """

    submit_action = ChoiceField(
        required=True,
        choices=(
            ("yes", "Confirm and continue"),
            ("no", "Return to summary"),
        ),
        label="Do you confirm that the information in this TIP is correct",
    )

    class Meta:
        model = Tip
        fields: list[str] = []

    def save(self, commit: bool = True):
        """
        Saves the provided data to the instance and confirms the answers based on
        specified confirmation details. Ensures that the answers cannot be confirmed
        without a proper submission action.

        :param commit: Boolean flag indicating whether to commit the changes to the
            database. Defaults to True.
        :type commit: bool
        :return: The saved instance.
        :rtype: Any
        """
        if self.cleaned_data["submit_action"] != "yes":
            raise ValueError("Cannot confirm answers without submitting")

        confirmation: dict[str, Any] = {
            "confirmed_by": self.cleaned_data["confirmed_by"],
            "confirmed_at": self.cleaned_data["confirmed_at"],
            "confirmation_role": self.cleaned_data["confirmation_role"],
        }
        self.instance.confirm_answers(confirmation)
        return super().save(commit)


class TipBulkReviewForm(ModelForm):
    """
    Represents a form for bulk reviewing tips, providing functionality to either review
    or bypass actions for multiple recommendations at once.

    The form allows users to provide a reason for bulk reviewing and confirm the
    reviewing process. It integrates with the Tip model to mark recommendations as
    reviewed based on user input, ensuring consistent updates with proper validation.

    :ivar bulk_review_reason: A text field enabling users to explain their reason
        for not taking actions on recommendations during the bulk review process.
    :type bulk_review_reason: str
    :ivar confirm_bulk_review: A choice field requiring users to confirm if they
        want to mark all remaining recommendations as reviewed.
    :type confirm_bulk_review: str
    """

    bulk_review_reason = CharField(
        label="Explain why you will not add an action",
        help_text="Provide a reason for bulk reviewing these tips.",
        required=False,
        validators=[MaxLengthValidator(1500)],
        widget=forms.Textarea(attrs={"rows": 10, "cols": 40, "max_words": 1500}),
    )
    confirm_bulk_review = ChoiceField(
        required=True,
        widget=forms.RadioSelect,
        choices=(
            ("yes", "Yes"),
            ("no", "No"),
        ),
        label="Do you want to mark all remaining other recommendations as reviewed",
        error_messages={"required": "Select yes if you have reviewed all the recommendations"},
    )

    class Meta:
        model = Tip
        fields: list[str] = []

    def clean(self) -> dict[str, Any] | None:
        cleaned_data = super().clean()
        if self.errors or not cleaned_data:
            return cleaned_data

        confirm = cleaned_data.get("confirm_bulk_review", "no")
        if confirm == "yes":
            cleaned_data["bulk_review_reason"] = "Not provided"
        return cleaned_data

    def save(self, commit=True):
        """
        Saves the form instance and handles the bulk processing of recommendations when commit is True.

        This method performs the following operations:
        - Iterates through filtered recommendation data.
        - Checks if a recommendation is already reviewed.
        - If not reviewed, applies the recommendation action based on user inputs.
        - Updates the instance accordingly.

        :param commit: A boolean flag indicating whether to commit the changes to the database. If True,
            the method processes the recommendations and saves the instance. Defaults to True.
        :type commit: bool
        :return: The form instance, after optionally committing the changes.
        """
        if commit:
            reason = self.cleaned_data["bulk_review_reason"]
            for recommendation, _, action in self.cleaned_data["filtered_recommendations_with_group"]:
                # If there is no action set for the recommendation,
                # then we go ahead and set the action as action_not_planned
                if self.instance.get_action(recommendation.id):
                    continue
                self.instance.set_recommendation_action(
                    RecommendationAction(
                        recommendation_reviewed="yes",
                        action_type="action_not_planned",
                        recommendation_id=recommendation.id,
                        recommendation_category="other",
                        action_details={"action_not_planned_reason": reason},
                        actioned_by=self.cleaned_data["actioned_by"],
                        actioned_time=self.cleaned_data["actioned_time"],
                    )
                )
        return super().save(commit=commit)


class TipSubmitForm(ModelForm):
    """
    Handles the creation and validation of the form for submitting tips after confirmation, requiring a
    user confirmation before proceeding.

    This class extends the `ModelForm` class, designed to include a boolean confirmation
    field. It is linked with the `Tip` model and uses the fields specified in its `Meta`
    class for form generation. The confirmation checkbox ensures that the user explicitly
    agrees before submitting the form.

    :ivar confirm: A boolean field requiring user confirmation with a checkbox.
    :type confirm: bool
    """

    CONFIRM_REQUIRED_MESSAGE = (
        "Confirm that your organisation's GovAssure senior responsible officer (SRO) "
        "has signed off the contents of this TIP"
    )

    confirm = BooleanField(
        required=True,
        widget=forms.CheckboxInput,
        label="TIP confirmation",
        error_messages={"required": CONFIRM_REQUIRED_MESSAGE},
    )
    # LGD - Lead government department is only applicable to peer reviews
    confirm_lgd = BooleanField(required=False, widget=forms.CheckboxInput, label="Lead Government Department (LGD)")

    class Meta:
        model = Tip
        fields: list[str] = []

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if obj := kwargs.get("instance"):
            if obj and obj.review.assessment.review_type == "peer_review":
                # Change the label for peer review flow
                self.fields["confirm"].label = "GovAssure senior responsible officer (SRO)"

    def save(self, commit=True):
        """
        Save the form instance after processing the current profile.

        This method extracts the `current_profile` key from the cleaned data, uses it to submit
        a report for the instance, and then proceeds to save the form instance. The save operation
        can either commit changes to the database or only prepare them based on the `commit` parameter.

        :param commit: Indicates whether to commit the save operation to the database.
                       Defaults to True.
        :type commit: bool
        :return: The saved instance of the form or model.
        :rtype: Any
        """
        current_profile = self.cleaned_data.pop("current_profile")
        extra = {}
        if self.instance.review.assessment.review_type == "peer_review":
            # Only peer review has confirm_by_lgd and also it is optional
            extra["confirm_by_lgd"] = self.cleaned_data.pop("confirm_lgd", False)
        else:
            extra["confirm_by_lgd"] = None
        extra["confirm"] = True
        self.instance.submit_report(current_profile, extra)
        return super().save(commit)
