import pytest
from django.urls import reverse
from django.contrib.auth import get_user_model

User = get_user_model()


@pytest.mark.django_db
def test_login_page_renders(client):
    """
    Simple smoke test to make sure the login page loads.
    If this fails, something is very wrong early on.
    """
    url = reverse("login")  # update if the URL name ever changes
    response = client.get(url)

    assert response.status_code == 200
    # check that the login form is actually being passed to the template
    assert "form" in response.context


@pytest.mark.django_db
def test_login_with_username(client):
    """
    Check that a user can log in using their username.
    """
    password = "TestPass123!"
    user = User.objects.create_user(
        username="freda",
        email="freda@example.com",
        password=password,
    )

    url = reverse("login")
    response = client.post(
        url,
        {"username": "freda", "password": password},
        follow=True,  # follow redirects so we end up on the final page
    )

    # After redirects, we should land on a normal page
    assert response.status_code == 200

    # The user attached to the final request should be logged in
    final_request = response.wsgi_request
    assert final_request.user.is_authenticated
    assert final_request.user.pk == user.pk


@pytest.mark.django_db
def test_login_with_email(client):
    """
    Check that login also works when the user enters their email
    instead of their username.
    """
    password = "TestPass123!"
    user = User.objects.create_user(
        username="freda2",
        email="freda2@example.com",
        password=password,
    )

    url = reverse("login")
    response = client.post(
        url,
        {"username": "freda2@example.com", "password": password},
        follow=True,
    )

    assert response.status_code == 200
    final_request = response.wsgi_request
    assert final_request.user.is_authenticated
    assert final_request.user.pk == user.pk


@pytest.mark.django_db
def test_login_rejects_invalid_credentials(client):
    """
    Make sure incorrect login details don’t authenticate the user.
    """
    # Create a real user so we know the credentials are genuinely wrong
    User.objects.create_user(
        username="real_user",
        email="real@example.com",
        password="CorrectPass123!",
    )

    url = reverse("login")
    response = client.post(
        url,
        {"username": "real_user", "password": "WrongPass999!"},
        follow=True,
    )

    assert response.status_code == 200
    final_request = response.wsgi_request
    assert not final_request.user.is_authenticated

    # The form should show an error message for invalid login
    form = response.context.get("form")
    assert form is not None
    assert form.errors
