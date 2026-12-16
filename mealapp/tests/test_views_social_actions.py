import pytest
from django.urls import reverse
from django.contrib.auth import get_user_model
from mealapp.models import Cuisine, Recipe

User = get_user_model()
pytestmark = pytest.mark.django_db


def create_user():
    # Small helper to create a standard test user
    return User.objects.create_user(
        username="freda",
        email="freda@test.com",
        password="Pass12345!!",
    )


def seed_recipe():
    # Reuse the same basic recipe setup across tests
    cuisine, _ = Cuisine.objects.get_or_create(
        name="Italian",
        defaults={"region": "europe"},
    )
    return Recipe.objects.create(
        title="Tomato Pasta",
        cuisine=cuisine,
        ingredients_text="tomato, pasta, salt",
        instructions_text="Boil pasta. Add sauce.",
    )
