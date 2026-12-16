from __future__ import annotations

import html
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import requests
from django.conf import settings
from django.db import transaction
from django.utils.text import slugify

from mealapp.models import Recipe, Cuisine

logger = logging.getLogger(__name__)

SPOONACULAR_API_BASE = "https://api.spoonacular.com"


class SpoonacularQuotaError(RuntimeError):
    """Raised when the Spoonacular daily API limit is reached."""
    pass


def _get_api_key() -> str:
    """
    Get the Spoonacular API key from Django settings.
    """
    api_key = getattr(settings, "SPOONACULAR_API_KEY", None)
    if not api_key:
        raise RuntimeError(
            "SPOONACULAR_API_KEY is not configured in Django settings."
        )
    return api_key


def _strip_html(text: str) -> str:
    """
    Remove simple HTML tags and clean up whitespace.
    Spoonacular summaries often include HTML markup.
    """
    if not text:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", text)
    no_tags = re.sub(r"\s+", " ", no_tags).strip()
    return html.unescape(no_tags)


def _shorten_sentences(text: str, max_sentences: int = 3) -> str:
    """
    Keep only the first few sentences of a longer block of text.
    """
    if not text:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(sentences[:max_sentences]).strip()


def _clean_summary(raw_summary: Optional[str]) -> str:
    """
    Convert Spoonacular's long HTML-style summary into
    a short, readable paragraph.
    """
    if not raw_summary:
        return ""
    stripped = _strip_html(raw_summary)
    return _shorten_sentences(stripped, max_sentences=3)


def _extract_ingredients_text(info: Dict[str, Any]) -> str:
    """
    Convert Spoonacular ingredients into a newline-separated string.
    This keeps ingredient handling consistent across APIs.
    """
    items: List[str] = []
    for ing in info.get("extendedIngredients") or []:
        line = ing.get("original") or ing.get("originalName") or ing.get("name")
        if not line:
            continue
        line = _strip_html(str(line))
        if line:
            items.append(line)

    return "\n".join(items).strip()


def _extract_instructions_text(info: Dict[str, Any]) -> str:
    """
    Extract cooking instructions.
    Falls back to step-by-step instructions if needed.
    """
    instructions = info.get("instructions")
    if instructions:
        return _strip_html(instructions)

    analyzed = info.get("analyzedInstructions") or []
    steps: List[str] = []
    for block in analyzed:
        for step in block.get("steps") or []:
            text = step.get("step")
            if text:
                steps.append(_strip_html(text))

    return "\n".join(steps).strip()


def _handle_response(resp: requests.Response) -> Dict[str, Any]:
    """
    Shared response handling for Spoonacular API calls.
    """
    if resp.status_code == 402:
        logger.warning("Spoonacular quota exceeded")
        raise SpoonacularQuotaError("SPOONACULAR_QUOTA_EXCEEDED")

    resp.raise_for_status()
    return resp.json()


# -------------------------------------------------------------------------
# Public API helpers
# -------------------------------------------------------------------------

def search_recipes(
    query: Optional[str] = None,
    cuisine: Optional[str] = None,
    number: int = 10,
) -> List[Dict[str, Any]]:
    """
    Search Spoonacular for recipes using the complexSearch endpoint.
    """
    params: Dict[str, Any] = {
        "apiKey": _get_api_key(),
        "number": max(1, min(number, 50)),
        "addRecipeInformation": True,
    }
    if query:
        params["query"] = query
    if cuisine and cuisine.upper() != "ANY":
        params["cuisine"] = cuisine

    resp = requests.get(
        f"{SPOONACULAR_API_BASE}/recipes/complexSearch",
        params=params,
        timeout=15,
    )
    data = _handle_response(resp)
    return data.get("results") or []


def get_recipe_information(spoon_id: int) -> Dict[str, Any]:
    """
    Fetch detailed information for a single Spoonacular recipe.
    """
    params = {
        "apiKey": _get_api_key(),
        "includeNutrition": False,
    }
    url = f"{SPOONACULAR_API_BASE}/recipes/{spoon_id}/information"
    resp = requests.get(url, params=params, timeout=15)
    return _handle_response(resp)


# -------------------------------------------------------------------------
# Mapping Spoonacular data to our Recipe model
# -------------------------------------------------------------------------

def _build_recipe_fields_from_info(info: Dict[str, Any]) -> Dict[str, Any]:
    """
    Convert Spoonacular JSON into fields used by the Recipe model.
    """
    title = info.get("title") or "Untitled recipe"
    summary = _clean_summary(info.get("summary"))
    instructions_text = _extract_instructions_text(info)
    ingredients_text = _extract_ingredients_text(info)

    nutrition = info.get("nutrition") or {}
    nutrients = nutrition.get("nutrients") or []

    calories = protein = carbs = fat = None
    for n in nutrients:
        name = (n.get("name") or "").lower()
        amount = n.get("amount")
        if amount is None:
            continue
        if "calories" in name:
            calories = int(round(amount))
        elif "protein" in name:
            protein = float(amount)
        elif "carbohydrate" in name:
            carbs = float(amount)
        elif "fat" in name:
            fat = float(amount)

    return {
        "title": title.strip(),
        "summary": summary,
        "instructions_text": instructions_text,
        "ingredients_text": ingredients_text,
        "image_url": info.get("image") or "",
        "source_name": info.get("sourceName") or "Spoonacular",
        "source_url": info.get("sourceUrl") or "",
        "calories": calories,
        "protein_g": protein,
        "carbs_g": carbs,
        "fat_g": fat,
    }


def _find_existing_recipe_by_spoon_id(spoon_id: int) -> Optional[Recipe]:
    """
    Try to find a recipe already linked to this Spoonacular ID.
    """
    token = f"spoonacular:{spoon_id}"
    return Recipe.objects.filter(external_id__icontains=token).first()


def _find_existing_recipe_by_title(title: str) -> Optional[Recipe]:
    """
    Fallback match using a loose title comparison.
    """
    slug = slugify(title)[:70]
    return Recipe.objects.filter(slug=slug).first()


@transaction.atomic
def create_or_update_recipe_from_spoonacular(
    info: Dict[str, Any]
) -> Tuple[Recipe, bool]:
    """
    Create or update a Recipe using Spoonacular data.
    Returns (recipe, created).
    """
    spoon_id = info.get("id")
    if not spoon_id:
        raise ValueError("Missing Spoonacular recipe ID")

    fields = _build_recipe_fields_from_info(info)

    recipe = _find_existing_recipe_by_spoon_id(spoon_id)
    created = False
    if not recipe:
        recipe = _find_existing_recipe_by_title(fields["title"])

    if not recipe:
        recipe = Recipe()
        created = True

    token = f"spoonacular:{spoon_id}"
    existing_ids = recipe.external_id or ""

    recipe.title = fields["title"]
    recipe.summary = fields["summary"]
    recipe.ingredients_text = fields["ingredients_text"]
    recipe.instructions_text = fields["instructions_text"]

    if fields["image_url"] and not recipe.image_url:
        recipe.image_url = fields["image_url"]

    recipe.source_name = recipe.source_name or fields["source_name"]
    recipe.source_url = recipe.source_url or fields["source_url"]

    if recipe.calories is None:
        recipe.calories = fields["calories"]
    if recipe.protein_g is None:
        recipe.protein_g = fields["protein_g"]
    if recipe.carbs_g is None:
        recipe.carbs_g = fields["carbs_g"]
    if recipe.fat_g is None:
        recipe.fat_g = fields["fat_g"]

    if token not in existing_ids:
        recipe.external_id = (existing_ids + "; " + token).strip("; ")

    recipe.save()
    return recipe, created


def find_best_match_for_recipe(recipe: Recipe) -> Optional[Dict[str, Any]]:
    """
    Try to enrich an existing recipe using Spoonacular data.
    Used by the management command.
    """
    title = (recipe.title or "").strip()
    if not title:
        return None

    cuisine_name = recipe.cuisine.name if recipe.cuisine else None
    results = search_recipes(query=title, cuisine=cuisine_name, number=3)
    if not results:
        return None

    best = results[0]
    spoon_id = best.get("id")
    if not isinstance(spoon_id, int):
        return None

    info = get_recipe_information(spoon_id)
    return {
        "instructions": _extract_instructions_text(info),
        "image_url": info.get("image") or "",
        "source_url": info.get("sourceUrl") or "",
        "spoonacular_id": spoon_id,
    }
