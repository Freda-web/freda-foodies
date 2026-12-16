# mealapp/services/plan.py

from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from django.db import transaction
from django.db.models import Q

from mealapp.models import Recipe, MealPlan, MealPlanItem
from mealapp.services.recommender import base_queryset_for_user


def _build_meal_pools(user) -> Dict[str, Any]:
    """
    Build querysets per meal type from the "safe" recipe pool.

    base_queryset_for_user(user) should already handle things like:
    - allergens
    - goals (low_carb, high_protein, etc.)
    - diet type / health flags (if you added them there)
    """
    base_qs = (
        base_queryset_for_user(user)
        .select_related("cuisine")
        .prefetch_related("allergens")
        .distinct()
    )

    pools: Dict[str, Any] = {
        "breakfast": base_qs.filter(
            Q(tags__icontains="breakfast")
            | Q(title__icontains="breakfast")
            | Q(title__icontains="pancake")
            | Q(title__icontains="omelette")
            | Q(title__icontains="granola")
            | Q(title__icontains="smoothie")
            | Q(title__icontains="toast")
        ),
        "lunch": base_qs.filter(
            Q(tags__icontains="lunch")
            | Q(title__icontains="lunch")
            | Q(tags__icontains="salad")
            | Q(title__icontains="salad")
            | Q(title__icontains="wrap")
            | Q(title__icontains="sandwich")
            | Q(title__icontains="bowl")
        ),
        "dinner": base_qs.filter(
            Q(tags__icontains="dinner")
            | Q(title__icontains="dinner")
            | Q(title__icontains="stew")
            | Q(title__icontains="curry")
            | Q(title__icontains="roast")
            | Q(title__icontains="bake")
            | Q(title__icontains="pasta")
        ),
        "snack": base_qs.filter(
            Q(tags__icontains="snack")
            | Q(title__icontains="snack")
            | Q(title__icontains="bite")
            | Q(title__icontains="bites")
            | Q(title__icontains="cookie")
            | Q(title__icontains="cookies")
            | Q(title__icontains="brownie")
            | Q(title__icontains="bar")
            | Q(title__icontains="muffin")
        ),
        "_all": base_qs,
    }

    # If a pool ends up empty, just fall back to the main safe pool
    for key in ("breakfast", "lunch", "dinner", "snack"):
        if not pools[key].exists():
            pools[key] = base_qs

    return pools


def _choose_recipe_for_meal(
    pools: Dict[str, Any],
    meal_type: str,
    used_ids: Set[int],
) -> Optional[Recipe]:
    """
    Pick one recipe for a slot.
    Tries to avoid repeats, but will fall back if needed.
    """
    qs = pools.get(meal_type) or pools["_all"]
    qs = qs.exclude(id__in=used_ids)

    if not qs.exists():
        qs = pools.get(meal_type) or pools["_all"]
        if not qs.exists():
            return None

    recipe = qs.order_by("?").first()
    if recipe:
        used_ids.add(recipe.id)
    return recipe


def generate_plan(
    user,
    target_kcal: int = 1800,
    days: int = 7,
    start_date: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """
    Build a weekly plan in memory (no DB writes).

    Notes:
    - Uses base_queryset_for_user(user) so it stays allergen/goal safe.
    - 4 meals per day: breakfast, lunch, dinner, snack.
    - start_date defaults to today.
    """
    if not getattr(user, "is_authenticated", False):
        return []

    pools = _build_meal_pools(user)
    if not pools["_all"].exists():
        return []

    if start_date is None:
        start_date = date.today()

    meal_types = ["breakfast", "lunch", "dinner", "snack"]
    used_ids: Set[int] = set()
    plan: List[Dict[str, Any]] = []

    for offset in range(days):
        day_date = start_date + timedelta(days=offset)
        day_meals: List[Dict[str, Any]] = []

        for mt in meal_types:
            recipe = _choose_recipe_for_meal(pools, mt, used_ids)
            day_meals.append(
                {
                    "meal_type": mt,
                    "recipe": recipe,
                }
            )

        plan.append(
            {
                "date": day_date,
                "meals": day_meals,
            }
        )

    return plan


@transaction.atomic
def generate_and_save_weekly_plan(
    user,
    start_date: Optional[date] = None,
    target_kcal: int = 1800,
) -> Tuple[MealPlan, List[MealPlanItem]]:
    """
    Generate a 7-day plan and save it (MealPlan + MealPlanItem).

    - Week is anchored to Monday.
    - If the week already exists, we wipe the items and rebuild them.
    """
    if start_date is None:
        today = date.today()
    else:
        today = start_date

    monday = today - timedelta(days=today.weekday())
    plan_data = generate_plan(
        user=user,
        target_kcal=target_kcal,
        days=7,
        start_date=monday,
    )

    meal_plan, _ = MealPlan.objects.get_or_create(
        user=user,
        start_date=monday,
    )

    # Clear old items for this week so we can regenerate cleanly
    MealPlanItem.objects.filter(meal_plan=meal_plan).delete()

    created_items: List[MealPlanItem] = []

    for day in plan_data:
        day_date = day["date"]
        for slot in day["meals"]:
            recipe = slot["recipe"]
            meal_type = slot["meal_type"]
            if recipe is None:
                continue

            item = MealPlanItem.objects.create(
                meal_plan=meal_plan,
                date=day_date,
                meal_type=meal_type,
                recipe=recipe,
            )
            created_items.append(item)

    return meal_plan, created_items
