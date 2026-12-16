import pytest
from django.contrib.auth import get_user_model

from mealapp.models import Recipe, Cuisine, RecipeLike
from mealapp.services.recommender import user_recommendations

User = get_user_model()


@pytest.mark.django_db
def test_user_recommendations_collab_filters_from_similar_users_not_random():
    # Build a small scenario where "similar users" should matter.
    # Alice and Bob overlap on one liked recipe, so Bob's other likes
    # should become good candidates for Alice.

    a = User.objects.create_user(
        username="alice",
        email="alice@example.com",
        password="Password123!",
    )
    b = User.objects.create_user(
        username="bob",
        email="bob@example.com",
        password="Password123!",
    )
    c = User.objects.create_user(
        username="charlie",
        email="charlie@example.com",
        password="Password123!",
    )

    # Just need a cuisine for the FK
    cuisine = Cuisine.objects.create(name="International", region="")

    # Shared liked item (this links Alice + Bob as "similar")
    r_shared = Recipe.objects.create(
        title="Grilled Chicken",
        cuisine=cuisine,
        ingredients_text="chicken, pepper, salt",
        calories=400,
    )

    # Bob likes this, Alice doesn't → should show up for Alice
    r_candidate = Recipe.objects.create(
        title="Garlic Chicken Bowl",
        cuisine=cuisine,
        ingredients_text="chicken, garlic, rice",
        calories=500,
    )

    # A spare recipe that exists, but the test doesn't depend on it
    r_other = Recipe.objects.create(
        title="Veggie Stir Fry",
        cuisine=cuisine,
        ingredients_text="broccoli, carrot, soy sauce",
        calories=350,
    )

    # If this starts appearing in recs, something is probably off
    r_irrelevant = Recipe.objects.create(
        title="Chocolate Cake Deluxe",
        cuisine=cuisine,
        ingredients_text="flour, sugar, cocoa",
        calories=700,
    )

    # Likes
    RecipeLike.objects.create(user=a, recipe=r_shared)

    RecipeLike.objects.create(user=b, recipe=r_shared)
    RecipeLike.objects.create(user=b, recipe=r_candidate)

    # Charlie likes the candidate too, but Charlie has no overlap with Alice.
    # This helps make sure we're not just recommending purely on "most liked".
    RecipeLike.objects.create(user=c, recipe=r_candidate)

    # Call recommender
    k = 10
    recs = user_recommendations(a, k=k)

    # Quick checks so we know we're getting clean output
    assert isinstance(recs, list)
    assert all(isinstance(r, Recipe) for r in recs)
    assert len(recs) <= k
    assert len({r.id for r in recs}) == len(recs)  # no duplicates

    rec_ids = {r.id for r in recs}

    # Don't recommend things the user already liked
    assert r_shared.id not in rec_ids

    # Candidate should be recommended because Bob (similar user) liked it
    assert r_candidate.id in rec_ids

    # Random unrelated items shouldn't sneak in
    assert r_irrelevant.id not in rec_ids

    
@pytest.mark.django_db
def test_user_recommendations_never_recommends_already_liked_items():
    """
    Small safety check: if the user already liked it, don't recommend it back to them.
    """
    user = User.objects.create_user(
        username="tester",
        email="tester@example.com",
        password="Password123!",
    )
    cuisine = Cuisine.objects.create(name="International-2", region="")

    r1 = Recipe.objects.create(
        title="Spicy Beans",
        cuisine=cuisine,
        ingredients_text="beans, pepper",
        calories=250,
    )
    RecipeLike.objects.create(user=user, recipe=r1)

    recs = user_recommendations(user, k=10)
    assert r1.id not in {r.id for r in recs}
