from django import forms
from django.core import signing
from django.db import connection

from webcaf.webcaf.models import Organisation
from webcaf.webcaf.utils.organisation_names import lock_organisation_identities, normalise_organisation_name


class OrganisationAdminForm(forms.ModelForm):
    """Shared validation; callers reserve identities before validating and saving."""

    def __init__(self, *args, organisation_names=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Imports pass their refreshed snapshot's normalized-name -> {pk: instance}
        # index. Admin/standalone forms retain the live database check below.
        self.organisation_names = organisation_names

    def clean_name(self):
        name = self.cleaned_data["name"]
        normalised_name = normalise_organisation_name(name)
        if self.organisation_names is None:
            existing_names = Organisation.objects.exclude(pk=self.instance.pk).values_list("name", flat=True)
            conflict = any(normalise_organisation_name(existing) == normalised_name for existing in existing_names)
        else:
            conflict = any(pk != self.instance.pk for pk in self.organisation_names.get(normalised_name, {}))
        if conflict:
            raise forms.ValidationError("An organisation with this name already exists (ignoring case and whitespace).")
        return name

    class Meta:
        model = Organisation
        fields = ["name", "gss_code", "organisation_type"]


class ConcurrentOrganisationAdminForm(OrganisationAdminForm):
    """Admin-only locking and optimistic browser revision checks, including reverts."""

    revision = forms.CharField(required=False, widget=forms.HiddenInput)
    revision_salt = "webcaf.organisation.admin.revision"
    revision_from_live = False
    stale_message = "This organisation changed while you were editing. Reload the page and review it before saving."

    @staticmethod
    def _revision(organisation):
        if organisation is None:
            return None
        return {
            "pk": organisation.pk,
            "name": organisation.name,
            "gss_code": organisation.gss_code,
            "organisation_type": organisation.organisation_type,
            # Detect domain-only imports and changes that restore the original values too.
            "history_id": organisation.history.order_by("-history_id").values_list("history_id", flat=True).first(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound and self.instance.pk:
            # Ordinary edits sign the values actually displayed, not a newer copy
            # fetched after get_object(). Reverts deliberately display old values,
            # so their baseline is instead the live record when the page opens.
            current = self.instance
            if self.revision_from_live:
                current = Organisation.objects.filter(pk=self.instance.pk).first()
            self.initial["revision"] = signing.dumps(self._revision(current), salt=self.revision_salt)

    def full_clean(self):
        if self.is_bound:
            if connection.in_atomic_block:
                lock_organisation_identities(
                    names=[self.data.get(self.add_prefix("name"), "")],
                    gss_codes=[self.data.get(self.add_prefix("gss_code"), "")],
                )
            if self.instance.pk:
                queryset = Organisation.objects.filter(pk=self.instance.pk)
                if connection.in_atomic_block:
                    queryset = queryset.select_for_update()
                self._current_revision = self._revision(queryset.first())
        super().full_clean()

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk:
            try:
                submitted = signing.loads(cleaned.get("revision", ""), salt=self.revision_salt)
            except signing.BadSignature:
                submitted = None
            if submitted is None or submitted != self._current_revision:
                raise forms.ValidationError(self.stale_message)
        return cleaned

    @property
    def changed_data(self):
        # The browser token is not an organisation change or an audit field.
        return [name for name in super().changed_data if name != "revision"]
