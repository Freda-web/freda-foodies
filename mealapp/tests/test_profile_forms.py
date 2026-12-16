import pytest
from django.contrib.auth import get_user_model

from mealapp.forms import RegistrationForm, ProfileForm
from mealapp.models import UserProfile, DietType

User = get_user_model()


# ---------------------------------------------------------------------
# RegistrationForm tests
# ---------------------------------------------------------------------

@pytest.mark.django_db
def test_registration_form_valid_creates_user_with_normalised_fields():
    """
    Basic happy path:
    valid data should create a user and clean up names/email properly.
    """
    form_data = {
        "first_name": "freda",
        "last_name": "foodie",
        "username": "  freda_user  ",  # extra spaces should be stripped
        "email": "TESTUSER@EXAMPLE.COM",
        "password1": "StrongPass123!",
        "password2": "StrongPass123!",
    }

    form = RegistrationForm(data=form_data)
    assert form.is_valid(), form.errors

    user = form.save()

    # Fields should be normalised before saving
    assert user.first_name == "Freda"
    assert user.last_name == "Foodie"
    assert user.username == "freda_user"
    assert user.email == "testuser@example.com"


@pytest.mark.django_db
def test_registration_form_rejects_duplicate_email_case_insensitive():
    """
    Emails should be unique, even if the case is different.
    """
    User.objects.create_user(
        username="existing_user",
        email="existing@example.com",
        password="Password123!",
    )

    form_data = {
        "first_name": "New",
        "last_name": "User",
        "username": "new_user",
        "email": "EXISTING@EXAMPLE.COM",  # same email, different case
        "password1": "StrongPass123!",
        "password2": "StrongPass123!",
    }

    form = RegistrationForm(data=form_data)
    assert not form.is_valid()
    assert "email" in form.errors
    assert "already registered" in form.errors["email"][0]


@pytest.mark.django_db
def test_registration_form_rejects_invalid_email_format():
    """
    Obvious invalid emails should fail validation.
    """
    form_data = {
        "first_name": "Test",
        "last_name": "User",
        "username": "testuser2",
        "email": "not-an-email",
        "password1": "StrongPass123!",
        "password2": "StrongPass123!",
    }

    form = RegistrationForm(data=form_data)
    assert not form.is_valid()
    assert "email" in form.errors


@pytest.mark.django_db
def test_registration_form_rejects_duplicate_username_case_insensitive():
    """
    Usernames should also be unique regardless of case.
    """
    User.objects.create_user(
        username="freda_user",
        email="freda@example.com",
        password="Password123!",
    )

    form_data = {
        "first_name": "Another",
        "last_name": "User",
        "username": "FREDA_USER",  # same username, different case
        "email": "another@example.com",
        "password1": "StrongPass123!",
        "password2": "StrongPass123!",
    }

    form = RegistrationForm(data=form_data)
    assert not form.is_valid()
    assert "username" in form.errors
    assert "already taken" in form.errors["username"][0]


# ---------------------------------------------------------------------
# ProfileForm tests (diet types, region, health flags)
# ---------------------------------------------------------------------

@pytest.mark.django_db
def test_profile_form_allows_single_diet_type():
    """
    ProfileForm should accept exactly one selected diet type.
    """
    user = User.objects.create_user(
        username="profile_user",
        email="profile@example.com",
        password="Password123!",
    )
    profile = UserProfile.objects.create(user=user)

    keto = DietType.objects.create(name="Keto")

    form_data = {
        "goal": "low_carb",
        "diet_types": [str(keto.id)],  # IDs expected for M2M fields
        "allergens": [],
        "region_preference": "asia",
        "diabetic_friendly": True,
        "hypertensive_friendly": False,
    }

    form = ProfileForm(data=form_data, instance=profile)
    assert form.is_valid(), form.errors

    saved_profile = form.save()
    selected = list(saved_profile.diet_types.all())

    assert selected == [keto]
    assert saved_profile.region_preference == "asia"
    assert saved_profile.diabetic_friendly is True
    assert saved_profile.hypertensive_friendly is False


@pytest.mark.django_db
def test_profile_form_rejects_multiple_diet_types():
    """
    Selecting more than one diet type should fail validation.
    """
    user = User.objects.create_user(
        username="multi_diet_user",
        email="multi@example.com",
        password="Password123!",
    )
    profile = UserProfile.objects.create(user=user)

    keto = DietType.objects.create(name="Keto")
    vegan = DietType.objects.create(name="Vegan")

    form_data = {
        "goal": "balanced",
        "diet_types": [str(keto.id), str(vegan.id)],
        "allergens": [],
        "region_preference": "europe",
        "diabetic_friendly": False,
        "hypertensive_friendly": False,
    }

    form = ProfileForm(data=form_data, instance=profile)
    assert not form.is_valid()
    assert "diet_types" in form.errors
    assert "only one diet type" in form.errors["diet_types"][0]
