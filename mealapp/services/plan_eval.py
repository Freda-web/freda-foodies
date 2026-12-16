# mealapp/services/plan_eval.py
# Quick checks for 7-day meal plans: calories, goals, allergens, and variety.

from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Tuple, Iterable, Optional, Any, Set
import numpy as np
from django.db.models import Q

from mealapp.models import Recipe, UserProfile  # adjust import if your app label differs

# -----------------------------
# Types / simple structs
# -----------------------------

RecipeDay = List[Recipe]
Plan = List[RecipeDay]  # e.g., 7 entries, each is a list[Recipe]

@dataclass(frozen=True)
class DaySummary:
    day_index: int
    recipes: List[int]           # recipe IDs
    calories_sum: float
    protein_sum: float
    carbs_sum: float
    fat_sum: float
    sodium_sum: float

@dataclass(frozen=True)
class PlanReport:
    days: int
    target_kcal: Optional[int]
    kcal_per_day: List[float]
    kcal_mean: float
    kcal_mae: float
    kcal_mape: float
    on_target_days: int
    allergy_violations: List[Tuple[int, int, int, str, List[str]]]  # (day, pos, recipe_id, title, violated_allergens)
    goal: Optional[str]
    goal_alignment: float  # 0..1 fraction of recipes hitting goal heuristics (if goal set)
    cuisine_diversity_count: int
    unique_recipes_ratio: float
    ingredient_overlap_mean_jaccard: float


# -----------------------------
# Helpers (safe field reads)
# -----------------------------

def _f(v: Optional[float]) -> float:
    # Convert None/blank to 0.0 without blowing up
    try:
        return float(v or 0.0)
    except Exception:
        return 0.0

def _protein(r: Recipe) -> float:
    return _f(getattr(r, "protein_g", None) or getattr(r, "protein", None))

def _carbs(r: Recipe) -> float:
    return _f(getattr(r, "carbs_g", None) or getattr(r, "carbs", None))

def _fat(r: Recipe) -> float:
    return _f(getattr(r, "fat_g", None) or getattr(r, "fat", None))

def _sodium(r: Recipe) -> float:
    return _f(getattr(r, "sodium_mg", None) or getattr(r, "sodium", None))

def _kcal(r: Recipe) -> float:
    return _f(getattr(r, "calories", None))

def _ingredients_tokens(r: Recipe) -> Set[str]:
    # Tokenise ingredient text so we can do simple overlap checks
    import re
    text = (getattr(r, "ingredients_text", "") or "")
    return {t.lower() for t in re.findall(r"[A-Za-z]+", text)}

def _goal_hit(r: Recipe, goal: Optional[str]) -> bool:
    # Rough rules just for evaluation (not “medical advice” levels of strict)
    if not goal:
        return True
    if goal == "low_carb":
        return _carbs(r) <= 30.0
    if goal == "high_protein":
        return _protein(r) >= 25.0
    if goal == "weight_loss":
        return _kcal(r) <= 500.0
    if goal == "weight_gain":
        return _kcal(r) >= 600.0
    # "balanced" or unknown -> treat as fine
    return True

def _day_summary(day_idx: int, day: RecipeDay) -> DaySummary:
    kcal = sum(_kcal(r) for r in day)
    prot = sum(_protein(r) for r in day)
    carb = sum(_carbs(r) for r in day)
    fat  = sum(_fat(r) for r in day)
    sod  = sum(_sodium(r) for r in day)
    return DaySummary(
        day_index=day_idx,
        recipes=[int(getattr(r, "id", 0)) for r in day],
        calories_sum=kcal,
        protein_sum=prot,
        carbs_sum=carb,
        fat_sum=fat,
        sodium_sum=sod,
    )


# -----------------------------
# Main evaluation
# -----------------------------

def evaluate_plan(
    user: Any,
    plan: Plan,
    target_kcal: Optional[int] = 1800,
) -> PlanReport:
    """
    Evaluate an N-day plan.

    Checks:
    - calories: MAE, MAPE, and how many days are within ±10%
    - allergens: list any “bad matches”
    - goal alignment: how often recipes match the goal rule
    - variety: cuisines count, unique recipe ratio, ingredient overlap
    """
    profile: Optional[UserProfile] = getattr(user, "userprofile", None)
    goal = getattr(profile, "goal", None) if profile else None

    day_summaries: List[DaySummary] = [
        _day_summary(i, day) for i, day in enumerate(plan)
    ]
    kcal_per_day = [ds.calories_sum for ds in day_summaries]

    # Calories metrics
    if target_kcal and target_kcal > 0 and kcal_per_day:
        mae = float(np.mean([abs(k - target_kcal) for k in kcal_per_day]))
        mape = float(np.mean([abs((k - target_kcal) / target_kcal) for k in kcal_per_day]))
        on_target = sum(1 for k in kcal_per_day if abs(k - target_kcal) <= 0.10 * target_kcal)
        kcal_mean = float(np.mean(kcal_per_day))
    else:
        mae = 0.0
        mape = 0.0
        on_target = 0
        kcal_mean = float(np.mean(kcal_per_day)) if kcal_per_day else 0.0

    # Allergy safety
    allergy_names: Set[str] = set()
    if profile and hasattr(profile, "allergens") and profile.allergens.exists():
        allergy_names = {a.name.lower() for a in profile.allergens.all()}

    violations: List[Tuple[int, int, int, str, List[str]]] = []
    if allergy_names:
        for d_i, day in enumerate(plan):
            for r_i, r in enumerate(day):
                r_all = [a.name.lower() for a in getattr(r, "allergens").all()] if hasattr(r, "allergens") else []
                bad = sorted(list(allergy_names.intersection(r_all)))
                if bad:
                    violations.append((d_i, r_i, int(getattr(r, "id", 0)), getattr(r, "title", "Untitled"), bad))

    # Goal alignment (fraction of recipes hitting goal rule)
    all_recipes = [r for day in plan for r in day]
    goal_hits = sum(1 for r in all_recipes if _goal_hit(r, goal))
    goal_alignment = float(goal_hits / len(all_recipes)) if all_recipes else 0.0

    # Diversity: cuisines count + unique ratio and ingredient overlap
    cuisines: Set[str] = set()
    recipe_ids_seen: Set[int] = set()
    ingredients_sets: List[Set[str]] = []

    for r in all_recipes:
        if getattr(r, "cuisine", None):
            cuisines.add(getattr(r.cuisine, "name", "").strip().lower())
        rid = int(getattr(r, "id", 0))
        recipe_ids_seen.add(rid)
        ingredients_sets.append(_ingredients_tokens(r))

    unique_ratio = float(len(recipe_ids_seen) / len(all_recipes)) if all_recipes else 0.0

    # Mean pairwise Jaccard overlap of ingredients (lower = more variety)
    def jaccard(a: Set[str], b: Set[str]) -> float:
        if not a and not b:
            return 0.0
        inter = len(a & b)
        union = len(a | b) or 1
        return float(inter / union)

    overlaps: List[float] = []
    for i in range(len(ingredients_sets)):
        for j in range(i + 1, len(ingredients_sets)):
            overlaps.append(jaccard(ingredients_sets[i], ingredients_sets[j]))
    overlap_mean = float(np.mean(overlaps)) if overlaps else 0.0

    return PlanReport(
        days=len(plan),
        target_kcal=target_kcal,
        kcal_per_day=kcal_per_day,
        kcal_mean=kcal_mean,
        kcal_mae=mae,
        kcal_mape=mape,
        on_target_days=on_target,
        allergy_violations=violations,
        goal=goal,
        goal_alignment=goal_alignment,
        cuisine_diversity_count=len(cuisines),
        unique_recipes_ratio=unique_ratio,
        ingredient_overlap_mean_jaccard=overlap_mean,
    )


# -----------------------------
# Convenience wrapper:
# generate + evaluate together
# -----------------------------

def generate_and_evaluate_7day_plan(
    user: Any,
    target_kcal: int = 1800,
    days: int = 7,
) -> Tuple[Plan, PlanReport]:
    """
    Generates a plan first, then runs evaluate_plan on it.
    """
    # defer import to avoid circulars
    from mealapp.services.plan import generate_plan

    raw = generate_plan(user=user, target_kcal=target_kcal, days=days)
    # raw is List[Tuple[List[Recipe], float]] (day_recipes, kcal) in our baseline
    plan: Plan = []
    for item in raw:
        if isinstance(item, tuple) and len(item) >= 1 and isinstance(item[0], list):
            plan.append(item[0])
        elif isinstance(item, list):
            plan.append(item)
        else:
            plan.append([])

    report = evaluate_plan(user=user, plan=plan, target_kcal=target_kcal)
    return plan, report
