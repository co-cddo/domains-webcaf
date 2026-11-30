from typing import Callable

from django import forms
from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible

from webcaf.webcaf.caf.field_providers import FieldProvider


@deconstructible
class WordCountValidator:
    """
    A custom validator to validate the word count against the max
    allowed wordcount and raise a validationError if the user word
    count in a field exceeds the given maximum allowed word count.
    """

    def __init__(self, max_words, label: str = "This field"):
        """
        Initializes the WordCountValidator with a maximum word count and an optional
        label.
        """
        self.max_words = max_words
        self.message = f"{label} must be {self.max_words:,} words or less"

    def __call__(self, words: str):
        word_count = len(words.split())
        if word_count > self.max_words:
            raise ValidationError(f"{self.message}")

    def __eq__(self, other):
        return (
            isinstance(other, WordCountValidator)
            and self.max_words == other.max_words
            and self.message == other.message
        )


def create_form(provider: FieldProvider) -> type[forms.Form]:  # noqa: C901
    """
    Creates a Django form class based on the fields specified by the
    FieldProvider. This decouples the form creation from the
    specifics of the assessment framework (or other document) being
    represented.
    """
    metadata = provider.get_metadata() or {}
    field_defs = provider.get_field_definitions()

    form_attributes: dict[str, forms.Field | Callable] = {}
    for field_def in field_defs:
        if field_def["type"] == "boolean":
            widget_attrs = field_def.get("widget_attrs", {})
            form_attributes[field_def["name"]] = forms.BooleanField(
                label=field_def["label"],
                required=field_def.get("required", False),
                widget=forms.CheckboxInput(attrs=widget_attrs),
            )
        elif field_def["type"] == "choice":
            widget = None
            if field_def.get("widget") == "radio":
                widget = forms.RadioSelect
            form_attributes[field_def["name"]] = forms.ChoiceField(  # type: ignore
                label=field_def["label"],
                choices=field_def["choices"],
                required=field_def.get("required", True),
                initial=field_def.get("initial"),
                widget=widget,
                error_messages=field_def.get("error_messages", {}),
            )
        elif field_def["type"] == "text":
            widget_attrs = field_def.get("widget_attrs", {})
            form_attributes[field_def["name"]] = forms.CharField(  # type: ignore
                label=field_def["label"],
                required=field_def.get("required", True),
                widget=forms.Textarea(attrs=widget_attrs) if widget_attrs else None,
                validators=(
                    [WordCountValidator(widget_attrs.get("max_words"), "")] if widget_attrs.get("max_words") else []
                ),
            )
        elif field_def["type"] == "hidden":
            widget_attrs = field_def.get("widget_attrs", {})
            form_attributes[field_def["name"]] = forms.CharField(  # type: ignore
                widget=forms.HiddenInput(attrs=widget_attrs) if widget_attrs else None,
            )

    form_class_name = f"Form_{metadata.get('code', '').replace('.', '_')}"

    def is_save_only(self) -> bool:
        """
        If this is bound (form submission) and contains save_action
        set to 'save-only', then return True
        :param self:
        :return:
        """
        return self.is_bound and self.data.get("save_action") == "save-only"

    form_attributes["is_save_only"] = is_save_only
    FormClass = type(form_class_name, (forms.Form,), form_attributes)

    def form_init(self, *args, **kwargs) -> None:
        """
        The __init__ method of the form class created in create_form is set to
        this function. It instanitates a FormHelper and uses the arguments
        passed to create_form to generate the form's layout (hence it's
        declared within it).
        """
        super(FormClass, self).__init__(*args, **kwargs)  # type: ignore
        # If the user posts save-only mode, then take out the
        # required validation
        if self.is_save_only():
            for field in self.fields.values():
                field.required = False

    FormClass.__init__ = form_init  # type: ignore

    return FormClass
