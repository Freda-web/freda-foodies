from django import forms
from django.contrib.auth.forms import UserCreationForm, AuthenticationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
import re

from .models import Cuisine, Allergen, DietType, Comment, UserProfile

# Strong email regex to catch obvious mistakes (not trying to be perfect)
EMAIL_STRONG_REGEX = r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
_email_re = re.compile(EMAIL_STRONG_REGEX)


# =====================================================================
#  AUTH / REGISTRATION / PROFILE / COMMENTS
# =====================================================================

class RegistrationForm(UserCreationForm):
    """
    Custom registration form used for sign-up.

    Adds:
    - stronger email validation
    - basic cleanup (capitalisation, trimming spaces)
    - Bootstrap-friendly widgets
    """
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(
            attrs={
                "placeholder": "Enter your email address",
                "class": "form-control rounded-pill",
                "type": "email",
                "pattern": EMAIL_STRONG_REGEX,
                "title": "Enter a valid email like name@example.com",
                "autocomplete": "email",
            }
        ),
       error_messages={"invalid": "Enter a valid email address format (e.g., name@example.com)."},
    )

    class Meta:
        model = User
        fields = (
            "first_name",
            "last_name",
            "username",
            "email",
            "password1",
            "password2",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Small helper to keep placeholders + autocomplete consistent
        field_styles = {
            "first_name": {
                "placeholder": "First name",
                "autocomplete": "given-name",
            },
            "last_name": {
                "placeholder": "Last name",
                "autocomplete": "family-name",
            },
            "username": {
                "placeholder": "Choose a username",
                "autocomplete": "username",
            },
            "password1": {
                "placeholder": "Create a password",
                "autocomplete": "new-password",
            },
            "password2": {
                "placeholder": "Confirm password",
                "autocomplete": "new-password",
            },
        }

        # Apply Bootstrap classes + extra attributes
        for name, attrs in field_styles.items():
            if name in self.fields:
                w = self.fields[name].widget
                css = w.attrs.get("class", "")
                w.attrs.update(
                    {
                        "class": f"{css} form-control rounded-pill".strip(),
                        **attrs,
                    }
                )

    def clean_first_name(self):
        # Tidy up spacing and capitalisation
        fn = (self.cleaned_data.get("first_name") or "").strip()
        return fn.title()

    def clean_last_name(self):
        ln = (self.cleaned_data.get("last_name") or "").strip()
        return ln.title()

    def clean_username(self):
        # Enforce case-insensitive uniqueness
        u = (self.cleaned_data.get("username") or "").strip()
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError("This username is already taken.")
        return u

    def clean_email(self):
        # Basic format check + uniqueness check
        e = (self.cleaned_data.get("email") or "").strip().lower()
        if not _email_re.fullmatch(e):
            raise ValidationError(
                "Enter a valid email address format (e.g., name@example.com)."
            )
        if User.objects.filter(email__iexact=e).exists():
            raise ValidationError("This email is already registered.")
        return e

    def save(self, commit=True):
        # Normalise fields before saving
        user = super().save(commit=False)
        user.username = (user.username or "").strip()
        user.email = (user.email or "").strip().lower()
        user.first_name = (user.first_name or "").strip().title()
        user.last_name = (user.last_name or "").strip().title()
        if commit:
            user.save()
        return user


class CommentForm(forms.ModelForm):
    """
    Form used for posting comments (with an optional star rating).
    """
    rating = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=5,
        widget=forms.NumberInput(
            attrs={
                "min": 1,
                "max": 5,
                "class": "form-control rounded-pill",
            }
        ),
        label="Rating (1–5, optional)",
    )

    class Meta:
        model = Comment
        fields = ["text", "rating"]
        widgets = {
            "text": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "Share your experience or tips…",
                    "class": "form-control",
                }
            ),
        }
        labels = {
            "text": "Your comment",
        }


class ProfileForm(forms.ModelForm):
    """
    Profile form shown on the 'My Profile' page.

    Lets users set:
    - their goal (weight loss, balanced, etc.)
    - one diet type (enforced in clean_diet_types)
    - allergens they want to avoid
    - region preference
    - basic health flags
    """

    class Meta:
        model = UserProfile
        fields = [
            "goal",
            "diet_types",
            "allergens",
            "region_preference",
            "diabetic_friendly",
            "hypertensive_friendly",
        ]
        widgets = {
            "goal": forms.Select(
                attrs={"class": "form-select rounded-pill"}
            ),
            # Diet types use checkboxes for UX, but backend enforces max 1
            "diet_types": forms.CheckboxSelectMultiple(),
            "allergens": forms.CheckboxSelectMultiple(),
            "region_preference": forms.Select(
                attrs={"class": "form-select rounded-pill"}
            ),
            "diabetic_friendly": forms.CheckboxInput(
                attrs={"class": "form-check-input"}
            ),
            "hypertensive_friendly": forms.CheckboxInput(
                attrs={"class": "form-check-input"}
            ),
        }

    def clean_diet_types(self):
        """
        Only allow ONE diet type to be selected.
        Allergens and health flags can still be multiple.
        """
        diet_types = self.cleaned_data.get("diet_types")
        if diet_types and len(diet_types) > 1:
            raise forms.ValidationError("Please choose only one diet type.")
        return diet_types


# =====================================================================
#  RECIPE LIST FILTERS / SEARCH
# =====================================================================

GOAL_CHOICES = [
    ("balanced", "Balanced"),
    ("weight_loss", "Weight loss"),
    ("weight_gain", "Weight gain"),
    ("low_carb", "Low carb"),
    ("high_protein", "High protein"),
]

REGION_CHOICES = [
    ("", "Any region"),
    ("africa", "Africa"),
    ("europe", "Europe"),
    ("asia", "Asia"),
    ("americas", "North & South America"),
    ("middle_east", "Middle East"),
]

ORDER_CHOICES = [
    ("", "Default"),
    ("title", "Title A→Z"),
    ("-id", "Newest"),
    ("calories", "Calories ↑"),
    ("-calories", "Calories ↓"),
    ("protein_g", "Protein ↑"),
    ("-protein_g", "Protein ↓"),
]


class RecipeFilterForm(forms.Form):
    """
    Form used on the recipe list page for searching and filtering.
    """
    q = forms.CharField(
        required=False,
        label="Search",
        widget=forms.TextInput(
            attrs={
                "placeholder": "What are you craving today?",
                "class": "form-control form-control-lg rounded-pill",
            }
        ),
    )

    cuisine = forms.ModelChoiceField(
        queryset=Cuisine.objects.order_by("name"),
        required=False,
        empty_label="Any cuisine",
        widget=forms.Select(attrs={"class": "form-select rounded-pill"}),
    )

    exclude_allergens = forms.ModelMultipleChoiceField(
        queryset=Allergen.objects.order_by("name"),
        required=False,
        label="Avoid allergens",
        widget=forms.CheckboxSelectMultiple(),
    )

    max_calories = forms.IntegerField(
        required=False,
        min_value=0,
        label="Max kcal",
        widget=forms.NumberInput(attrs={"class": "form-control rounded-pill"}),
    )

    min_protein = forms.IntegerField(
        required=False,
        min_value=0,
        label="Min protein (g)",
        widget=forms.NumberInput(attrs={"class": "form-control rounded-pill"}),
    )

    goal = forms.ChoiceField(
        choices=[("", "No goal")] + GOAL_CHOICES,
        required=False,
        widget=forms.Select(attrs={"class": "form-select rounded-pill"}),
    )

    region = forms.ChoiceField(
        choices=REGION_CHOICES,
        required=False,
        widget=forms.Select(attrs={"class": "form-select rounded-pill"}),
    )

    diabetic_friendly = forms.BooleanField(
        required=False,
        label="Diabetic-friendly",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    hypertensive_friendly = forms.BooleanField(
        required=False,
        label="Hypertension-friendly",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    order_by = forms.ChoiceField(
        choices=ORDER_CHOICES,
        required=False,
        widget=forms.Select(attrs={"class": "form-select rounded-pill"}),
    )

    def clean_order_by(self):
        """
        Extra safety check so only allowed ordering values
        are passed through to the ORM.
        """
        ob = (self.cleaned_data.get("order_by") or "").strip()
        valid = {c[0] for c in ORDER_CHOICES}
        return ob if ob in valid else ""


# =====================================================================
#  EMAIL-OR-USERNAME LOGIN FORM
# =====================================================================

class EmailOrUsernameAuthenticationForm(AuthenticationForm):
    """
    Login form that lets users enter either their email or username
    in a single input field.
    """
    username = forms.CharField(
        label="Email or Username",
        widget=forms.TextInput(
            attrs={
                "autofocus": True,
                "placeholder": "Enter email or username",
                "class": "form-control rounded-pill",
                "autocomplete": "username",
            }
        ),
    )

    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Enter your password",
                "class": "form-control rounded-pill",
                "autocomplete": "current-password",
            }
        ),
    )
