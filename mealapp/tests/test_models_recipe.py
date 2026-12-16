# mealapp/tests/test_models_recipe.py
import pytest
from mealapp.models import Recipe, Cuisine


@pytest.mark.django_db
def test_smart_title_uses_existing_title():
    cuisine = Cuisine.objects.create(name="Italian", region="europe")
    r = Recipe.objects.create(title="Custom Lasagna", cuisine=cuisine)

    # If a title already exists, smart_title() should just return it
    assert r.smart_title() == "Custom Lasagna"


@pytest.mark.django_db
def test_smart_title_builds_from_ingredients_and_cuisine():
    cuisine = Cuisine.objects.create(name="Mexican", region="americas")
    r = Recipe.objects.create(
        title="",
        cuisine=cuisine,
        ingredients_text="chicken, onion, beans"
    )

    title = r.smart_title()

    # Generated title should include the cuisine and at least one ingredient
    assert "Mexican" in title
    assert any(word in title for word in ["Chicken", "Onion", "Beans"])


@pytest.mark.django_db
def test_ingredients_list_parses_comma_separated():
    r = Recipe.objects.create(
        title="Test",
        ingredients_text="chicken, rice,   beans "
    )

    # Extra spaces should be stripped and items split correctly
    assert r.ingredients_list == ["chicken", "rice", "beans"]


@pytest.mark.django_db
def test_ingredients_list_parses_json_list():
    r = Recipe.objects.create(
        title="Test",
        ingredients_text='["chicken", "rice", "beans"]'
    )

    # JSON-style lists should also be handled properly
    assert r.ingredients_list == ["chicken", "rice", "beans"]
