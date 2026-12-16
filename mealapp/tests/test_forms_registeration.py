import pytest
from django.contrib.auth.models import User

from mealapp.forms import RegistrationForm


pytestmark = pytest.mark.django_db


def _valid_payload(**overrides):
    """
    Small helper that returns a valid registration payload.
    Individual tests can override fields so we don’t repeat ourselves.
    """
    data = {
        "first_name": "freda",
        "last_name": "bazuaye",
        "username": "freda123",
        "email": "freda@example.com",
        "password1": "StrongPass123!!",
        "password2": "StrongPass123!!",
    }
    data.update(overrides)
    return data


def test_registration_form_accepts_valid_data_and_normalises_fields():
    form = RegistrationForm(data=_valid_payload(
        first_name="  fReDa  ",
        last_name="  bAzUaYe ",
        email="  FReDa@Example.COM  ",
        username="  freda123  ",
    ))
    assert form.is_valid(), form.errors

    user = form.save()
    user.refresh_from_db()

    # Check that fields were cleaned up properly before saving
    assert user.first_name == "Freda"
    assert user.last_name == "Bazuaye"
    assert user.email == "freda@example.com"
    assert user.username == "freda123"


def test_registration_form_rejects_invalid_email_format():
    form = RegistrationForm(data=_valid_payload(email="not-an-email"))
    assert not form.is_valid()

    # Email should fail validation with a helpful message
    assert "email" in form.errors
    assert "valid email address format" in str(form.errors["email"]).lower()


def test_registration_form_rejects_duplicate_email_case_insensitive():
    # Create an existing user with the same email in a different case
    User.objects.create_user(
        username="otheruser",
        email="FREDA@EXAMPLE.COM",
        password="x"
    )

    form = RegistrationForm(data=_valid_payload(email="freda@example.com"))
    assert not form.is_valid()
    assert "email" in form.errors
    assert "already registered" in str(form.errors["email"]).lower()


def test_registration_form_rejects_duplicate_username_case_insensitive():
    User.objects.create_user(
        username="Freda123",
        email="someoneelse@example.com",
        password="x"
    )

    form = RegistrationForm(data=_valid_payload(username="freda123"))
    assert not form.is_valid()
    assert "username" in form.errors
    assert "already taken" in str(form.errors["username"]).lower()


def test_registration_form_strips_username_before_saving():
    form = RegistrationForm(data=_valid_payload(username="  freda123  "))
    assert form.is_valid(), form.errors

    user = form.save()
    assert user.username == "freda123"
