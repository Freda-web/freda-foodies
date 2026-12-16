import pytest
from django.urls import reverse
from django.contrib.auth import get_user_model

from mealapp.models import Cuisine, Recipe

User = get_user_model()
pytestmark = pytest.mark.django_db


def seed_recipe():
    # Helper to create a basic recipe used across multiple tests
    cuisine = Cuisine.objects.create(name="Italian", region="europe")
    return Recipe.objects.create(
        title="Tomato Pasta",
        cuisine=cuisine,
        ingredients_text="tomato, pasta, salt",
        instructions_text="Boil pasta. Add sauce.",
        summary="Simple pasta recipe.",
        external_id="test-001",
    )


def test_guest_can_browse_recipes_explore_page(client):
    seed_recipe()
    url = reverse("recipe_list")
    resp = client.get(url)

    # Browse page should load for guests
    assert resp.status_code == 200


def test_guest_cannot_search_recipes_redirects_to_login(client):
    seed_recipe()
    url = reverse("recipe_list")
    resp = client.get(url, {"q": "pasta"})

    # Searching is restricted, so guests should be redirected to login
    assert resp.status_code == 302
    assert reverse("login") in resp["Location"]


def test_logged_in_user_can_search_recipes(client):
    seed_recipe()
    User.objects.create_user(
        username="freda",
        email="freda@test.com",
        password="Pass12345!!",
    )
    assert client.login(username="freda", password="Pass12345!!")

    url = reverse("recipe_list")
    resp = client.get(url, {"q": "pasta"})

    assert resp.status_code == 200
    assert "pasta" in resp.content.decode().lower()


def test_recipe_detail_loads_for_guest(client):
    recipe = seed_recipe()
    url = reverse("recipe_detail", kwargs={"id": recipe.id})
    resp = client.get(url)

    # Anyone should be able to view a recipe detail page
    assert resp.status_code == 200


def test_recipe_detail_404_for_invalid_id(client):
    url = reverse("recipe_detail", kwargs={"id": 999999})
    resp = client.get(url)

    # Invalid IDs should return a proper 404
    assert resp.status_code == 404
