# mealapp/management/commands/import_spoonacular_recipes.py

import os
import time
import re
import html
from typing import Any, Dict, List, Optional, Tuple

import requests
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from mealapp.models import Recipe, Cuisine


# ----------------------------
# Basic cleaning helpers
# ----------------------------
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")

def strip_html(s: str) -> str:
    if not s:
        return ""
    s = html.unescape(s)
    s = TAG_RE.sub(" ", s)
    s = WS_RE.sub(" ", s).strip()
    return s

def join_ingredients(extended_ingredients: List[Dict[str, Any]]) -> str:
    # store as comma-separated (matches your existing parsing logic)
    parts: List[str] = []
    for ing in (extended_ingredients or []):
        txt = (ing.get("original") or ing.get("name") or "").strip()
        if txt:
            parts.append(strip_html(txt))
    # de-dupe keep order
    seen = set()
    out = []
    for p in parts:
        key = p.lower()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return ", ".join(out)


# ----------------------------
# Optional "not keto" detection
# (Spoonacular diet tags aren't always strict)
# ----------------------------
NOT_KETO_KEYWORDS = {
    "rice", "noodles", "pasta", "bread", "flour", "tortilla", "bun", "cake",
    "sugar", "honey", "syrup", "potato", "corn", "oats", "wheat", "beans",
    "lentil", "lentils", "chickpea", "chickpeas",
}

def looks_not_keto(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in NOT_KETO_KEYWORDS)


# ----------------------------
# Region 
# Spoonacular only supports some official cuisine strings for cuisine=
# Everything else must be searched via query=
# ----------------------------
REGION_STRATEGIES: Dict[str, List[Tuple[Optional[str], Optional[str]]]] = {
    "africa": [
        ("African", None),            # real cuisine filter
        (None, "Moroccan"),           # keyword searches (work even if cuisine filter doesn't exist)
        (None, "Nigerian"),
        (None, "Ghanaian"),
        (None, "Ethiopian"),
        (None, "Kenyan"),
        (None, "Egyptian"),
        (None, "Tunisian"),
        (None, "Algerian"),
        (None, "South African"),
    ],
    "middle_east": [
        ("Middle Eastern", None),     # real cuisine filter
        ("Mediterranean", None),      # real cuisine filter
        ("Jewish", None),             # real cuisine filter
        (None, "Lebanese"),
        (None, "Turkish"),
        (None, "Persian"),
        (None, "Iranian"),
        (None, "Syrian"),
        (None, "Palestinian"),
        (None, "Iraqi"),
        (None, "Saudi"),
        (None, "Emirati"),
        (None, "Qatari"),
        (None, "Kuwaiti"),
        (None, "Yemeni"),
        (None, "Jordanian"),
    ],
}


class Command(BaseCommand):
    help = "Import recipes from Spoonacular and clean into local Recipe model."

    def add_arguments(self, parser):
        parser.add_argument("--query", type=str, default="", help="Extra free text query (optional)")
        parser.add_argument("--diet", type=str, default="", help="Diet tag (optional), e.g. ketogenic")
        parser.add_argument("--region", type=str, default="africa", help="Target region: africa/middle_east")
        parser.add_argument("--number", type=int, default=20, help="How many UNIQUE recipes to create")
        parser.add_argument("--sleep", type=float, default=0.35, help="Seconds between API calls (rate-limit friendly)")
        parser.add_argument("--dry-run", action="store_true", help="Fetch + show, but do not save recipes")

    def handle(self, *args, **opts):
        api_key = os.getenv("SPOONACULAR_API_KEY")
        if not api_key:
            self.stderr.write(self.style.ERROR("Missing SPOONACULAR_API_KEY environment variable."))
            self.stderr.write("Example (Git Bash): export SPOONACULAR_API_KEY='your_key_here'")
            return

        region = (opts["region"] or "").strip().lower()
        diet = (opts["diet"] or "").strip()
        user_query = (opts["query"] or "").strip()
        target = int(opts["number"])
        sleep_s = float(opts["sleep"])
        dry_run = bool(opts["dry_run"])

        strategies = REGION_STRATEGIES.get(region, [])
        if not strategies:
            self.stderr.write(self.style.ERROR(
                f"No strategies configured for region='{region}'. "
                f"Available: {', '.join(REGION_STRATEGIES.keys())}"
            ))
            return

        self.stdout.write(f"Region: {region}")
        self.stdout.write("Strategies:")
        for cuisine_name, kw in strategies:
            if cuisine_name and kw:
                self.stdout.write(f" - cuisine={cuisine_name} + query={kw}")
            elif cuisine_name:
                self.stdout.write(f" - cuisine={cuisine_name}")
            else:
                self.stdout.write(f" - query={kw}")
        self.stdout.write(f"Target unique imports: {target}")
        if diet:
            self.stdout.write(f"Diet filter: {diet}")
        if user_query:
            self.stdout.write(f"Extra query: {user_query}")
        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN enabled (no DB writes)."))

        created_count = 0
        seen_ids = set()  # avoid repeats from different strategies

        for cuisine_name, keyword in strategies:
            if created_count >= target:
                break

            # Combine keyword strategy + user's extra query
            combined_query = " ".join([x for x in [keyword, user_query] if x]).strip()

            ids = self.search_recipe_ids(
                api_key=api_key,
                cuisine=cuisine_name,
                diet=diet,
                query=combined_query,
                take=(target - created_count),
            )

            # De-dupe IDs across strategies
            ids = [rid for rid in ids if rid not in seen_ids]
            for rid in ids:
                seen_ids.add(rid)

            if not ids:
                continue

            for rid in ids:
                if created_count >= target:
                    break

                data = self.get_recipe_information(api_key, rid)
                if not data:
                    continue

                saved = self.save_recipe_from_spoonacular(data, region=region, dry_run=dry_run)
                if saved is None:
                    # either skipped (keto guard) or failed
                    time.sleep(sleep_s)
                    continue

                # saved can be existing or newly created depending on external_id
                
                if getattr(saved, "pk", None):
                    # real saved object
                    msg_title = saved.title or saved.smart_title()
                    self.stdout.write(self.style.SUCCESS(f"Imported/updated: {msg_title} (id={saved.id})"))
                else:
                    # dry run
                    msg_title = saved.title or saved.smart_title()
                    self.stdout.write(self.style.SUCCESS(f"[DRY RUN] Would import: {msg_title}"))

                # Only count as "created" if it was newly created in DB
                if getattr(saved, "_created_new", False):
                    created_count += 1

                time.sleep(sleep_s)

        self.stdout.write(self.style.SUCCESS(f"Done. Unique imports created: {created_count}"))

    # ----------------------------
    # Spoonacular API calls
    # ----------------------------
    def search_recipe_ids(
        self,
        api_key: str,
        cuisine: Optional[str],
        diet: str,
        query: str,
        take: int = 10
    ) -> List[int]:
        url = "https://api.spoonacular.com/recipes/complexSearch"
        params: Dict[str, Any] = {
            "apiKey": api_key,
            "number": max(1, min(int(take), 50)),
            "addRecipeInformation": False,
        }
        if cuisine:
            params["cuisine"] = cuisine
        if diet:
            params["diet"] = diet
        if query:
            params["query"] = query

        r = requests.get(url, params=params, timeout=20)
        if r.status_code != 200:
            self.stderr.write(self.style.ERROR(f"Search failed ({r.status_code}): {r.text[:200]}"))
            return []

        payload = r.json()
        results = payload.get("results") or []
        ids = []
        for x in results:
            try:
                ids.append(int(x["id"]))
            except Exception:
                pass
        return ids

    def get_recipe_information(self, api_key: str, recipe_id: int) -> Optional[Dict[str, Any]]:
        url = f"https://api.spoonacular.com/recipes/{recipe_id}/information"
        params = {
            "apiKey": api_key,
            "includeNutrition": True,
        }
        r = requests.get(url, params=params, timeout=20)
        if r.status_code != 200:
            self.stderr.write(self.style.ERROR(f"Info failed ({r.status_code}) for {recipe_id}: {r.text[:200]}"))
            return None
        return r.json()

    # ----------------------------
    # Save / update in DB
    # ----------------------------
    def save_recipe_from_spoonacular(self, data: Dict[str, Any], region: str, dry_run: bool = False) -> Optional[Recipe]:
        title = (data.get("title") or "").strip()
        image_url = (data.get("image") or "").strip()

        ingredients_text = join_ingredients(data.get("extendedIngredients") or [])
        instructions_text = strip_html(data.get("instructions") or "")
        summary = strip_html(data.get("summary") or "")
        tags = ", ".join([t for t in (data.get("dishTypes") or []) if t])

        # If user asked for keto, guard against obvious carb high meals.
        # (Only applies guard when "ketogenic" is intended.)
        
        if looks_not_keto(f"{title} {ingredients_text} {summary}"):
            return None

        external_id = str(data.get("id") or "").strip()
        if not external_id:
            return None

        # Cuisine mapping:
        # Spoonacular gives cuisines like ["African"] or ["Middle Eastern"]
        spoon_cuisines = data.get("cuisines") or []
        cuisine_label = (spoon_cuisines[0] if spoon_cuisines else "International").strip() or "International"

        # Ensure Cuisine exists
        cuisine_obj, _ = Cuisine.objects.get_or_create(
            name=cuisine_label,
            defaults={"region": region},
        )

        # Keep cuisine.region aligned (but do not overwrite International/World if you want them blank)
        if cuisine_obj.name.lower() not in ("international", "world"):
            if cuisine_obj.region != region:
                cuisine_obj.region = region
                if not dry_run:
                    cuisine_obj.save(update_fields=["region"])

        # Nutrition parsing
        calories = None
        protein_g = None
        carbs_g = None
        fat_g = None
        sodium_mg = None

        nutrition = data.get("nutrition") or {}
        nutrients = nutrition.get("nutrients") or []
        by_name = {(n.get("name") or "").lower(): n for n in nutrients}

        def get_amount(key: str) -> Optional[float]:
            n = by_name.get(key.lower())
            if not n:
                return None
            try:
                return float(n.get("amount"))
            except Exception:
                return None

        calories = get_amount("Calories")
        protein_g = get_amount("Protein")
        carbs_g = get_amount("Carbohydrates")
        fat_g = get_amount("Fat")
        sodium_mg = get_amount("Sodium")

        # Dry-run: build an object (not saved) so output looks nice
        if dry_run:
            obj = Recipe(
                external_id=external_id,
                title=title,
                cuisine=cuisine_obj,
                image_url=image_url,
                ingredients_text=ingredients_text,
                instructions_text=instructions_text,
                summary=summary,
                tags=tags,
                source_name="Spoonacular",
                source_url=data.get("sourceUrl") or "",
                calories=int(calories) if calories is not None else None,
                protein_g=protein_g,
                carbs_g=carbs_g,
                fat_g=fat_g,
                sodium_mg=sodium_mg,
            )
            obj._created_new = True  # treat as “would create”
            return obj

        # Real save/update
        obj, created = Recipe.objects.get_or_create(
            external_id=external_id,
            defaults={
                "title": title,
                "cuisine": cuisine_obj,
                "image_url": image_url,
                "ingredients_text": ingredients_text,
                "instructions_text": instructions_text,
                "summary": summary,
                "tags": tags,
                "source_name": "Spoonacular",
                "source_url": data.get("sourceUrl") or "",
                "calories": int(calories) if calories is not None else None,
                "protein_g": protein_g,
                "carbs_g": carbs_g,
                "fat_g": fat_g,
                "sodium_mg": sodium_mg,
            },
        )

        if created:
            obj._created_new = True
            return obj

        # Update existing (refresh behaviour)
        obj.title = title or obj.title
        obj.cuisine = cuisine_obj
        obj.image_url = image_url or obj.image_url
        obj.ingredients_text = ingredients_text or obj.ingredients_text
        obj.instructions_text = instructions_text or obj.instructions_text
        obj.summary = summary or obj.summary
        obj.tags = tags or obj.tags
        obj.source_name = "Spoonacular"
        obj.source_url = data.get("sourceUrl") or obj.source_url

        # Only overwrite nutrition when provided
        if calories is not None:
            obj.calories = int(calories)
        if protein_g is not None:
            obj.protein_g = protein_g
        if carbs_g is not None:
            obj.carbs_g = carbs_g
        if fat_g is not None:
            obj.fat_g = fat_g
        if sodium_mg is not None:
            obj.sodium_mg = sodium_mg

        obj._created_new = False
        obj.save()
        return obj
