# # mealapp/services/recommender.py

# """
# Recommendation utilities for Freda's Foodies.

# - similar_recipes(recipe, k=8)
#     Content-based: finds recipes with similar text (title, ingredients, tags, summary)
#     using TF-IDF + cosine similarity.

# - user_recommendations(user, k=12)
#     Hybrid (collaborative + content-based):
#         1. Use user–recipe likes to find similar users (Jaccard on liked sets).
#         2. Build collaborative scores for recipes liked by similar users.
#         3. Build content-based scores from recipes similar to the user’s liked items.
#         4. Combine both into a final score:
#                final = 0.7 * collaborative_score + 0.3 * content_score
#         5. Return the top-k highest scoring recipes the user has not already liked.

#          -respects saved preferences (when available):
#         - region_preference (Cuisine.region)
#         - allergens (exclude any matching recipe allergens)
#         - diet_types (basic rules; keto is strict via keyword blacklist)
#         - goal (basic nutrition thresholds when fields exist)
#         - diabetic_friendly / hypertensive_friendly (basic thresholds + keyword checks)

# Notes:
# - This is heuristic-based filtering because datasets vary.
# - It prefers "do not show clearly-wrong recipes" over "always return k recipes".
# """

# from __future__ import annotations

# from collections import Counter, defaultdict
# from typing import Iterable, List, Dict, Set, Optional

# from django.contrib.auth import get_user_model
# from django.db.models import Q

# from ..models import Recipe, RecipeLike, UserProfile, DietType

# # Optional TF-IDF bits — if sklearn isn’t installed, we degrade .
# try:
#     from sklearn.feature_extraction.text import TfidfVectorizer
#     from sklearn.metrics.pairwise import cosine_similarity

#     SKLEARN_AVAILABLE = True
# except Exception:  # pragma: no cover
#     SKLEARN_AVAILABLE = False


# User = get_user_model()


# # ---------------------------------------------------------------------
# # Preference rules (heuristics)
# # ---------------------------------------------------------------------

# # Keto: hard blacklist (catches rice/noodles/pasta etc even if macros missing)
# NOT_KETO_KEYWORDS = {
#     # grains / starch
#     "rice", "fried rice", "jasmine rice", "basmati", "brown rice", "white rice",
#     "noodle", "noodles", "ramen", "udon", "soba", "spaghetti", "pasta", "macaroni",
#     "bread", "bun", "bagel", "wrap", "tortilla", "pita", "naan", "chapati",
#     "flour", "wheat", "corn", "cornflour", "starch", "cornstarch",
#     "oat", "oats", "granola", "cereal",
#     "potato", "potatoes", "yam", "sweet potato",
#     "beans", "lentil", "lentils", "chickpea", "chickpeas",
#     # sugar / sweet
#     "sugar", "brown sugar", "honey", "maple syrup", "syrup", "agave",
#     "jam", "jelly", "sweetened", "dessert", "cake", "cookie", "cookies",
# }

# # For diabetic-friendly: avoid obvious sugar-forward items if we can’t trust macros
# HIGH_SUGAR_KEYWORDS = {
#     "sugar", "brown sugar", "honey", "maple syrup", "syrup", "agave",
#     "candy", "chocolate", "cookie", "cookies", "cake", "dessert", "ice cream",
#     "sweetened", "soda", "cola",
# }

# # Shared helper

# def _recipe_corpus(recipes: Iterable[Recipe]) -> List[str]:
#     docs: List[str] = []
#     for r in recipes:
#         parts = [
#             getattr(r, "title", "") or "",
#             getattr(r, "ingredients_text", "") or "",
#             getattr(r, "tags", "") or "",
#             getattr(r, "summary", "") or "",
#         ]
#         docs.append(" ".join(parts))
#     return docs


# def _jaccard(a: Set[int], b: Set[int]) -> float:
#     if not a and not b:
#         return 0.0
#     inter = len(a & b)
#     union = len(a | b)
#     return inter / union if union else 0.0


# def _text_blob(r: Recipe) -> str:
#     """Lower-cased combined text for keyword heuristics."""
#     return " ".join(
#         [
#             (r.title or ""),
#             (r.ingredients_text or ""),
#             (r.tags or ""),
#             (r.summary or ""),
#         ]
#     ).lower()


# def _safe_profile(user: User) -> Optional[UserProfile]:
#     try:
#         return UserProfile.objects.select_related("user").prefetch_related(
#             "diet_types", "allergens"
#         ).get(user=user)
#     except Exception:
#         return None



# # Content-based: similar_recipes



# def similar_recipes(recipe: Recipe, k: int = 8) -> List[Recipe]:
#     """
#     Returns up to k recipes that are text-similar to the given recipe.

#     Uses TF-IDF + cosine similarity (content-based).
#     If sklearn isn't available, we return [] (no random fallback).
#     """
#     # If sklearn isn't available, don't guess.
#     if not SKLEARN_AVAILABLE:
#         return []

#     # Pull candidates (everything except the current recipe)
#     others_qs = Recipe.objects.exclude(id=recipe.id)

#     # Nothing to compare against
#     if not others_qs.exists():
#         return []

#     try:
#         other_list = list(others_qs)

#         # Build corpus: first doc is the "anchor" recipe, then all others
#         all_recipes = [recipe] + other_list
#         corpus = _recipe_corpus(all_recipes)

#         # If the anchor has  no text, similarity will be invalid
#         if not corpus[0].strip():
#             return []

#         vectorizer = TfidfVectorizer(stop_words="english")
#         tfidf_matrix = vectorizer.fit_transform(corpus)

#         # Similarity of anchor vs all other recipes
#         sim_scores = cosine_similarity(tfidf_matrix[0:1], tfidf_matrix[1:]).flatten()

#         # Keep only genuinely similar items (> 0.0). This prevents “random” suggestions.
#         scored = [(r, float(score)) for r, score in zip(other_list, sim_scores) if score > 0.0]

#         # Sort highest similarity first
#         scored.sort(key=lambda x: x[1], reverse=True)

#         return [r for r, _score in scored[:k]]

#     except Exception:
#         # If TF-IDF fails for any reason, don't fall back to random ordering.
#         return []

# # Hybrid: collaborative + content-based user_recommendations

# def _content_scores_from_likes(
#     user_like_ids: Set[int],
#     k: int = 12,
#     per_anchor: int = 16,
# ) -> Counter[int]:
#     scores: Counter[int] = Counter()

#     if not user_like_ids:
#         return scores

#     # Skip content-based scoring entirely when TF-IDF is unavailable
#     if not SKLEARN_AVAILABLE:
#         return scores

#     anchors = list(
#         Recipe.objects.filter(id__in=user_like_ids)
#         .order_by("-id")[:3]
#     )

#     for anchor in anchors:
#         neighbours = similar_recipes(anchor, k=per_anchor)
#         for rank, rec in enumerate(neighbours):
#             weight = 1.0 / (1 + rank)
#             scores[rec.id] += weight

#     return scores



# def _apply_profile_filters(qs, profile: UserProfile):
#     """
#     Apply saved preferences to a Recipe queryset.
#     Designed to be strict enough to stop obviously-wrong items (rice/noodles for keto),
#     while not killing results when nutrition fields are missing.
#     """
#     if not profile:
#         return
    
#     # Region preference
#     # ---------------------------
#     if profile.region_preference:
#         qs = qs.filter(cuisine__region=profile.region_preference)

#     # Allergen exclusion
#     avoid_allergen_ids = list(profile.allergens.values_list("id", flat=True))
#     if avoid_allergen_ids:
#         qs = qs.exclude(allergens__id__in=avoid_allergen_ids)

#     # ---------------------------
#     # Diet type rules (basic)
#     # ---------------------------
#     diet_names = set(profile.diet_types.values_list("name", flat=True))
#     diet_names_norm = {d.strip().lower() for d in diet_names if d}

#     # Keto (strict)
#     if "keto" in diet_names_norm:
#         # If carbs_g exists, enforce a reasonable cap; if missing, allow and rely on keyword blacklist.
#         qs = qs.exclude(
#             Q(title__iregex=r".*(" + "|".join(map(lambda s: s.replace(" ", r"\s+"), NOT_KETO_KEYWORDS)) + r").*")
#             | Q(ingredients_text__iregex=r".*(" + "|".join(map(lambda s: s.replace(" ", r"\s+"), NOT_KETO_KEYWORDS)) + r").*")
#             | Q(tags__iregex=r".*(" + "|".join(map(lambda s: s.replace(" ", r"\s+"), NOT_KETO_KEYWORDS)) + r").*")
#             | Q(summary__iregex=r".*(" + "|".join(map(lambda s: s.replace(" ", r"\s+"), NOT_KETO_KEYWORDS)) + r").*")
#         ).exclude(
#             # Only exclude by carbs when carbs_g is present (NULL-safe)
#             carbs_g__isnull=False, carbs_g__gt=25
#         )

#     # Vegan (very rough keyword exclusion for obvious animal products)
#     if "vegan" in diet_names_norm:
#         non_vegan = ["chicken", "beef", "pork", "bacon", "fish", "salmon", "tuna", "shrimp", "egg", "eggs", "milk", "cheese", "butter", "yogurt", "cream", "honey"]
#         qs = qs.exclude(
#             Q(ingredients_text__iregex=r".*(" + "|".join(non_vegan) + r").*")
#             | Q(title__iregex=r".*(" + "|".join(non_vegan) + r").*")
#         )

#     # Vegetarian (exclude obvious meats/fish)
#     if "vegetarian" in diet_names_norm:
#         non_veg = ["chicken", "beef", "pork", "bacon", "fish", "salmon", "tuna", "shrimp", "lamb"]
#         qs = qs.exclude(
#             Q(ingredients_text__iregex=r".*(" + "|".join(non_veg) + r").*")
#             | Q(title__iregex=r".*(" + "|".join(non_veg) + r").*")
#         )

#     # Goal rules (macro-based when fields exist)
    
#     goal = (profile.goal or "").strip().lower()

#     if goal == "low_carb":
#         qs = qs.exclude(carbs_g__isnull=False, carbs_g__gt=35)

#     if goal == "high_protein":
#         # Prefer recipes with protein_g present and reasonably high
#         qs = qs.exclude(protein_g__isnull=False, protein_g__lt=15)

#     if goal == "weight_loss":
#         qs = qs.exclude(calories__isnull=False, calories__gt=550)

#     if goal == "weight_gain":
#         qs = qs.exclude(calories__isnull=False, calories__lt=450)

#     # ---------------------------
#     # Health flags
#     # ---------------------------
#     if profile.hypertensive_friendly:
#         # sodium threshold if available
#         qs = qs.exclude(sodium_mg__isnull=False, sodium_mg__gt=650)

#     if profile.diabetic_friendly:
#         # crude sugar keyword exclusion + carbs threshold if available
#         qs = qs.exclude(
#             Q(title__iregex=r".*(" + "|".join(HIGH_SUGAR_KEYWORDS) + r").*")
#             | Q(ingredients_text__iregex=r".*(" + "|".join(HIGH_SUGAR_KEYWORDS) + r").*")
#             | Q(tags__iregex=r".*(" + "|".join(HIGH_SUGAR_KEYWORDS) + r").*")
#             | Q(summary__iregex=r".*(" + "|".join(HIGH_SUGAR_KEYWORDS) + r").*")
#         ).exclude(carbs_g__isnull=False, carbs_g__gt=45)

#     return qs.distinct()


# def user_recommendations(user: User, k: int = 12) -> List[Recipe]:
#     if user is None or not getattr(user, "is_authenticated", False):
#         return []

#     user_like_ids: Set[int] = set(
#         RecipeLike.objects.filter(user=user).values_list("recipe_id", flat=True)
#     )
#     if not user_like_ids:
#         return []
    
#     # Collaborative scores (user–user)
#     likes = RecipeLike.objects.exclude(user=user).values("user_id", "recipe_id")

#     user_to_recipes: Dict[int, Set[int]] = defaultdict(set)
#     for row in likes:
#         user_to_recipes[row["user_id"]].add(row["recipe_id"])

#     collaborative_scores: Counter[int] = Counter()

#     if user_to_recipes:
#         target_set = user_like_ids
#         user_sim: Dict[int, float] = {}

#         for other_user_id, other_set in user_to_recipes.items():
#             sim = _jaccard(target_set, other_set)
#             if sim > 0.0:
#                 user_sim[other_user_id] = sim

#         for other_user_id, sim in user_sim.items():
#             for rid in user_to_recipes[other_user_id]:
#                 if rid in user_like_ids:
#                     continue
#                 collaborative_scores[rid] += sim

#     # ------------------------------------------------------------------
#     # Content-based scores from liked recipes
#     # ------------------------------------------------------------------
#     content_scores: Counter[int] = _content_scores_from_likes(
#         user_like_ids=user_like_ids,
#         k=k,
#         per_anchor=16,
#     )

#     # ------------------------------------------------------------------
#     # Combine both into final scores
#     # ------------------------------------------------------------------
#     candidate_ids: Set[int] = set(collaborative_scores.keys()) | set(content_scores.keys())
#     candidate_ids.difference_update(user_like_ids)

#     if not candidate_ids:
#         return []

#     alpha, beta = 0.7, 0.3
#     final_scores: List[tuple[int, float]] = []

#     for rid in candidate_ids:
#         score = alpha * float(collaborative_scores.get(rid, 0.0)) + beta * float(
#             content_scores.get(rid, 0.0)
#         )
#         if score > 0.0:
#             final_scores.append((rid, score))

#     if not final_scores:
#         return []

#     final_scores.sort(key=lambda x: x[1], reverse=True)
#     top_ids_ranked = [rid for rid, _ in final_scores[: k * 5]]  # over-select for filtering

#     # ------------------------------------------------------------------
#     # ✅ Apply preference filtering here
#     # ------------------------------------------------------------------
#     profile = _safe_profile(user)

#     qs = Recipe.objects.filter(id__in=top_ids_ranked).select_related("cuisine").prefetch_related("allergens")

#     qs = _apply_profile_filters(qs, profile)

#     # Preserve ranking order
#     filtered_map = {r.id: r for r in qs}
#     ordered: List[Recipe] = []
#     for rid in top_ids_ranked:
#         r = filtered_map.get(rid)
#         if r is not None:
#             ordered.append(r)
#         if len(ordered) >= k:
#             break

#     return ordered

# mealapp/services/recommender.py
from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple
import math

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from mealapp.models import Recipe, RecipeLike, UserProfile


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def _safe_text(x: Optional[str]) -> str:
    return (x or "").strip()


def _recipe_text_production(recipe: Recipe) -> str:
    return " ".join(
        filter(
            None,
            [
                _safe_text(getattr(recipe, "title", "")),
                _safe_text(getattr(recipe, "ingredients_text", "")),
                _safe_text(getattr(recipe, "tags", "")),
                _safe_text(getattr(recipe, "summary", "")),
            ],
        )
    )


def _normalise(v: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(v))
    return v if norm == 0 else (v / norm)


def _jaccard(a: Set[int], b: Set[int]) -> float:
    if not a and not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    union = len(a | b)
    return float(inter / union) if union else 0.0


# ------------------------------------------------------------
# Profile filtering (diet/allergens/etc.)
# ------------------------------------------------------------

def _apply_profile_filters(qs, profile):
    """
    Always return a queryset.
    If profile is missing, return the original qs unchanged.
    """
    if not profile:
        return qs

    # If your real project has different field names, keep your existing logic.
    diet = getattr(profile, "diet", None)
    if diet:
        qs = qs.filter(diet_types__icontains=diet)

    allergens = getattr(profile, "allergens", None)
    if allergens and hasattr(allergens, "exists") and allergens.exists():
        allergen_names = list(allergens.values_list("name", flat=True))
        for a in allergen_names:
            qs = qs.exclude(ingredients_text__icontains=a)

    return qs


# ------------------------------------------------------------
# Content-based similarity (used on recipe detail page)
# ------------------------------------------------------------

def similar_recipes(recipe: Recipe, k: int = 8) -> List[Recipe]:
    recipes = list(Recipe.objects.all().order_by("id"))
    if not recipes:
        return []

    corpus = [_recipe_text_production(r) for r in recipes]
    vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    X = vectorizer.fit_transform(corpus)

    try:
        idx = next(i for i, r in enumerate(recipes) if r.id == recipe.id)
    except StopIteration:
        return []

    sims = cosine_similarity(X[idx], X).ravel()
    sims[idx] = -1.0  # exclude itself

    ranked_idx = np.argsort(-sims)[:k]
    return [recipes[i] for i in ranked_idx if sims[i] > 0]


# ------------------------------------------------------------
# Hybrid recommendations (used on "Recommended for you")
# ------------------------------------------------------------

def user_recommendations(user, k: int = 12, cf_weight: float = 0.7, cb_weight: float = 0.3) -> List[Recipe]:
    """
    Hybrid recommender:
      - Collaborative: user-user Jaccard on likes
      - Content: TF-IDF user profile from liked recipes
      - Merge: weighted normalised sum
    Returns [] when there isn't enough signal (by design).
    """
    user_like_ids = set(
        RecipeLike.objects.filter(user=user).values_list("recipe_id", flat=True)
    )
    if not user_like_ids:
        return []

    # Load profile (optional)
    profile = None
    try:
        profile = UserProfile.objects.get(user=user)
    except Exception:
        profile = None

    # ---- Collaborative scores ----
    by_user: Dict[int, Set[int]] = {}
    for uid, rid in RecipeLike.objects.values_list("user_id", "recipe_id"):
        by_user.setdefault(int(uid), set()).add(int(rid))

    target_uid = int(getattr(user, "id"))
    target_likes = by_user.get(target_uid, set())

    sims: List[Tuple[int, float]] = []
    for other_uid, other_likes in by_user.items():
        if other_uid == target_uid:
            continue
        sim = _jaccard(target_likes, other_likes)
        if sim > 0:
            sims.append((other_uid, sim))

    sims.sort(key=lambda x: x[1], reverse=True)
    sims = sims[:50]  # cap neighbours

    cf_scores: Dict[int, float] = {}
    for other_uid, sim in sims:
        for rid in by_user.get(other_uid, set()):
            if rid in user_like_ids:
                continue
            cf_scores[int(rid)] = cf_scores.get(int(rid), 0.0) + float(sim)

    # ---- Content scores ----
    recipes = list(Recipe.objects.all().order_by("id"))
    if not recipes:
        return []

    id_to_idx = {int(r.id): i for i, r in enumerate(recipes)}
    corpus = [_recipe_text_production(r) for r in recipes]
    vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    X = vectorizer.fit_transform(corpus)

    train_idxs = [id_to_idx[rid] for rid in user_like_ids if rid in id_to_idx]
    cb_scores: Dict[int, float] = {}

    if train_idxs:
        user_vec = np.asarray(X[train_idxs].mean(axis=0)).ravel()
        user_vec = _normalise(user_vec)

        raw_scores = X @ user_vec
        scores = np.asarray(raw_scores).ravel()

        for i, r in enumerate(recipes):
            rid = int(r.id)
            if rid in user_like_ids:
                continue
            if float(scores[i]) > 0:
                cb_scores[rid] = float(scores[i])
    # If both are empty, no recommendations (correct behaviour)
    if not cf_scores and not cb_scores:
        return []

    # ---- Combine (min-max normalised) ----
    def norm(scores: Dict[int, float]) -> Dict[int, float]:
        if not scores:
            return {}
        vals = list(scores.values())
        lo, hi = min(vals), max(vals)
        if hi == lo:
            return {k: 1.0 for k in scores}
        return {k: (v - lo) / (hi - lo) for k, v in scores.items()}

    cf_w = max(0.0, float(cf_weight))
    cb_w = max(0.0, float(cb_weight))
    total = cf_w + cb_w
    if total == 0:
        cf_w, cb_w = 0.7, 0.3
        total = 1.0
    cf_w /= total
    cb_w /= total

    cf_n = norm(cf_scores)
    cb_n = norm(cb_scores)

    combined: Dict[int, float] = {}
    for rid in set(cf_n.keys()) | set(cb_n.keys()):
        combined[rid] = (cf_w * cf_n.get(rid, 0.0)) + (cb_w * cb_n.get(rid, 0.0))

    ranked_ids = [rid for rid, _ in sorted(combined.items(), key=lambda kv: kv[1], reverse=True)]
    if not ranked_ids:
        return []

    qs = Recipe.objects.filter(id__in=ranked_ids)
    qs = _apply_profile_filters(qs, profile)

    recs = list(qs)
    by_id = {int(r.id): r for r in recs}
    ordered = [by_id[rid] for rid in ranked_ids if rid in by_id]

    return ordered[:k]

# ------------------------------------------------------------
# Safe recipe pool for the weekly meal planner
# ------------------------------------------------------------

_PLAN_MEAT = [
    "beef", "pork", "bacon", "sausage", "ham", "lamb", "veal", "turkey",
    "chicken", "duck", "mince", "steak", "prosciutto",
]
_PLAN_FISH = [
    "fish", "salmon", "tuna", "cod", "trout", "prawns", "shrimp", "crab",
    "mussels", "sardines", "anchovies",
]
_PLAN_DAIRY_EGG = [
    "milk", "cheese", "butter", "yogurt", "yoghurt", "cream", "parmesan",
    "mozzarella", "egg", "eggs", "mayonnaise",
]


def base_queryset_for_user(user):
    """
    Recipes that are safe for this user, based on their saved profile.
    Used by the weekly meal planner (services/plan.py).

    Applies: allergens, goal, region, diet types and health flags.
    Same rules as the recipe list's "Filter meals for me" mode.
    If the user has no profile yet, every recipe is returned.
    """
    qs = Recipe.objects.all()

    profile = (
        UserProfile.objects.filter(user=user)
        .prefetch_related("diet_types", "allergens")
        .first()
    )
    if not profile:
        return qs

    # Allergens (exclude by id)
    allergen_ids = list(profile.allergens.values_list("id", flat=True))
    if allergen_ids:
        qs = qs.exclude(allergens__in=allergen_ids)

    # Goal
    goal = (profile.goal or "").strip()
    if goal == "low_carb":
        qs = qs.filter(carbs_g__isnull=False, carbs_g__lte=30)
    elif goal == "high_protein":
        qs = qs.filter(protein_g__isnull=False, protein_g__gte=25)
    elif goal == "weight_loss":
        qs = qs.filter(calories__isnull=False, calories__lte=500)
    elif goal == "weight_gain":
        qs = qs.filter(calories__isnull=False, calories__gte=600)
    elif goal == "balanced":
        qs = qs.filter(calories__isnull=False, calories__gte=400, calories__lte=700)

    # Region
    region = (profile.region_preference or "").strip()
    if region:
        qs = qs.filter(cuisine__region=region)

    # Diet types
    diets = set()
    for name in profile.diet_types.values_list("name", flat=True):
        key = (name or "").strip().lower().replace("-", " ")
        if key in ("keto", "low carb"):
            diets.add("keto")
        elif key == "dairy free":
            diets.add("dairy_free")
        elif key == "gluten free":
            diets.add("gluten_free")
        elif key in ("vegan", "vegetarian", "pescatarian"):
            diets.add(key)

    if "keto" in diets:
        qs = qs.filter(carbs_g__isnull=False, carbs_g__lte=20)
    if "vegan" in diets:
        for w in _PLAN_MEAT + _PLAN_FISH + _PLAN_DAIRY_EGG:
            qs = qs.exclude(ingredients_text__icontains=w)
    if "vegetarian" in diets:
        for w in _PLAN_MEAT + _PLAN_FISH:
            qs = qs.exclude(ingredients_text__icontains=w)
    if "pescatarian" in diets:
        for w in _PLAN_MEAT:
            qs = qs.exclude(ingredients_text__icontains=w)
    if "dairy_free" in diets:
        for w in _PLAN_DAIRY_EGG:
            qs = qs.exclude(ingredients_text__icontains=w)
    if "gluten_free" in diets:
        for w in ["wheat", "barley", "rye", "pasta", "breadcrumbs", "flour"]:
            qs = qs.exclude(ingredients_text__icontains=w)

    # Health flags
    if profile.diabetic_friendly:
        qs = qs.filter(carbs_g__isnull=False, carbs_g__lte=40)
    if profile.hypertensive_friendly:
        qs = qs.filter(sodium_mg__isnull=False, sodium_mg__lte=600)

    return qs