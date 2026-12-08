from django import forms


class CookieSettingsForm(forms.Form):
    analytics = forms.ChoiceField(
        label="Analytics cookies (optional)",
        choices=[
            ("true", "Use cookies that measure my website use"),
            ("false", "Do not use cookies that measure my website use"),
        ],
        widget=forms.RadioSelect,
        error_messages={
            "required": "Select whether to use analytics cookies",
            "invalid_choice": "Select whether to use analytics cookies",
        },
    )
