import pytest
from django.urls import reverse
from django.test import Client
from django.contrib.auth import get_user_model

from mealapp.models import (
    Cuisine,
    Recipe,
    Allergen,
    DietType,
    UserProfile,
)

User = get_user_model()


def _get_recipes_from_response(response):
    
    ctx = response.context
    if isinstance(ctx, (list, tuple)):
        ctx = ctx[-1]

    data = ctx.flatten() if hasattr(ctx, "flatten") else ctx
    return list(data["recipes"])


@pytest.mark.django_db
def test_filter_for_me_respects_region_diet_and_allergens():
    # Create a user with profile preferences and make sure "Filter meals for me"
    # actually follows them (region, diet type, allergens, etc.)

    user = User.objects.create_user(
        username="filter_user",
        email="filter@example.com",
        password="TestPassword123!",
    )

    profile = UserProfile.objects.create(
        user=user,
        goal="low_carb",
        region_preference="asia",
        diabetic_friendly=True,      # keeps carbs sensible
        hypertensive_friendly=False,
    )

    # Diet type: Keto
    keto_dt, _ = DietType.objects.get_or_create(name="Keto")
    profile.diet_types.set([keto_dt])

    # Avoid nuts
    nuts = Allergen.objects.create(name="Nuts")
    profile.allergens.add(nuts)
    profile.save()

    # Cuisines
    cuisine_asia = Cuisine.objects.create(name="Thai", region="asia")
    cuisine_europe = Cuisine.objects.create(name="Italian", region="europe")

    # Recipes: 1 good match + a few that should get filtered out
    ok_recipe = Recipe.objects.create(
        title="Thai Chicken Salad",
        cuisine=cuisine_asia,
        ingredients_text="chicken, lettuce, olive oil",
        calories=350,
        carbs_g=10,
        protein_g=30,
        sodium_mg=400,
    )

    # Wrong region
    wrong_region = Recipe.objects.create(
        title="Italian Chicken Salad",
        cuisine=cuisine_europe,
        ingredients_text="chicken, lettuce, olive oil",
        calories=350,
        carbs_g=10,
        protein_g=30,
        sodium_mg=400,
    )

    # Has an allergen the user wants to avoid
    with_allergen = Recipe.objects.create(
        title="Thai Peanut Noodles",
        cuisine=cuisine_asia,
        ingredients_text="rice noodles, peanuts, soy sauce",
        calories=400,
        carbs_g=30,
        protein_g=15,
        sodium_mg=500,
    )
    with_allergen.allergens.add(nuts)

    # Not keto-friendly (obvious carb ingredient + high carbs)
    not_keto = Recipe.objects.create(
        title="Thai Fried Rice",
        cuisine=cuisine_asia,
        ingredients_text="rice, chicken, eggs, peas",
        calories=600,
        carbs_g=70,
        protein_g=25,
        sodium_mg=500,
    )

    client = Client()
    client.force_login(user)

    url = reverse("recipe_list")
    response = client.get(url, {"from_profile": "1"})

    assert response.status_code == 200

    recipes = _get_recipes_from_response(response)
    recipe_ids = {r.id for r in recipes}

    # Only the matching recipe should show up
    assert ok_recipe.id in recipe_ids
    assert wrong_region.id not in recipe_ids
    assert with_allergen.id not in recipe_ids
    assert not_keto.id not in recipe_ids


@pytest.mark.django_db
def test_filter_for_me_respects_hypertensive_flag():
    """
    If hypertensive_friendly is turned on, recipes with very high sodium
    shouldn't make it through the personalised filter.
    """
    user = User.objects.create_user(
        username="bp_user",
        email="bp@example.com",
        password="TestPassword123!",
    )

    profile = UserProfile.objects.create(
        user=user,
        goal="balanced",
        region_preference="africa",
        diabetic_friendly=False,
        hypertensive_friendly=True,   
    )

    cuisine_africa = Cuisine.objects.create(name="Ghanaian", region="africa")

    ok_recipe = Recipe.objects.create(
        title="Light Soup",
        cuisine=cuisine_africa,
        ingredients_text="chicken, tomato, onion",
        calories=450,
        carbs_g=30,
        protein_g=25,
        sodium_mg=500,
    )

    salty_recipe = Recipe.objects.create(
        title="Very Salty Stew",
        cuisine=cuisine_africa,
        ingredients_text="beef, salt, stock cubes",
        calories=500,
        carbs_g=20,
        protein_g=30,
        sodium_mg=900,
    )

    client = Client()
    client.force_login(user)

    url = reverse("recipe_list")
    response = client.get(url, {"from_profile": "1"})

    assert response.status_code == 200

    recipes = _get_recipes_from_response(response)
    recipe_ids = {r.id for r in recipes}

    assert ok_recipe.id in recipe_ids
    assert salty_recipe.id not in recipe_ids
