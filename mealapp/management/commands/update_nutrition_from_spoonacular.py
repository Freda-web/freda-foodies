import logging
import time
from typing import Optional

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from mealapp.models import Recipe

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Backfill / refresh nutrition (calories + macros) from Spoonacular for "
        "recipes that have a 'spoonacular:<id>' token in external_id."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=100,
            help="Max number of recipes to try updating in this run (default: 100).",
        )
        parser.add_argument(
            "--only-missing",
            action="store_true",
            help=(
                "Only target recipes where at least one main nutrition field "
                "(calories/macros) is missing or zero."
            ),
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help=(
                "Always refresh from Spoonacular even if nutrition values "
                "already exist locally."
            ),
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=1.0,
            help="Pause (seconds) between API calls to avoid rate limiting.",
        )

    # --------- Helpers -------------------------------------------------

    def _extract_spoon_id(self, external_id: str) -> Optional[int]:
        """
        Grab the Spoonacular recipe ID from external_id.

        external_id can contain multiple sources, for example:
          'edamam:xyz; spoonacular:12345'

        just scan the tokens and return the first valid spoonacular ID.
        """
        if not external_id:
            return None
        parts = [p.strip() for p in external_id.split(";") if p.strip()]
        for p in parts:
            if p.lower().startswith("spoonacular:"):
                try:
                    return int(p.split(":", 1)[1])
                except (ValueError, IndexError):
                    return None
        return None

    def _has_full_nutrition(self, recipe: Recipe) -> bool:
        """
        Quick “do we already have everything?” check.

        This is mainly to avoid wasting API calls.
        """
        if not recipe.calories or recipe.calories <= 0:
            return False
        if recipe.protein_g is None:
            return False
        if recipe.carbs_g is None:
            return False
        if recipe.fat_g is None:
            return False
        if recipe.sodium_mg is None:
            return False
        return True

    # --------- Main command --------------------------------------------

    def handle(self, *args, **options):
        api_key = getattr(settings, "SPOONACULAR_API_KEY", None)
        if not api_key:
            raise CommandError(
                "SPOONACULAR_API_KEY is not set in your Django settings. "
                "Add it to settings (or environment) before running this command."
            )

        limit = options["limit"]
        only_missing = options["only_missing"]
        force = options["force"]
        sleep = options["sleep"]

        # Only recipes that actually have a Spoonacular token in external_id
        qs = Recipe.objects.filter(external_id__icontains="spoonacular:")

        # If only_missing is enabled, narrow down to recipes with gaps in nutrition
        if only_missing:
            qs = qs.filter(
                Q(calories__isnull=True) | Q(calories__lte=0)
                | Q(protein_g__isnull=True)
                | Q(carbs_g__isnull=True)
                | Q(fat_g__isnull=True)
                | Q(sodium_mg__isnull=True)
            )

        qs = qs.order_by("-id")[:limit]

        total = qs.count()
        if total == 0:
            self.stdout.write(
                self.style.WARNING(
                    "No Spoonacular recipes matched the current filters."
                )
            )
            return

        mode_desc = []
        if only_missing:
            mode_desc.append("only_missing=True")
        if force:
            mode_desc.append("force=True")
        mode_str = ", ".join(mode_desc) or "default mode"

        self.stdout.write(
            self.style.NOTICE(
                f"Found {total} Spoonacular-backed recipe(s) to consider "
                f"(limit={limit}, {mode_str})."
            )
        )

        updated = 0
        skipped = 0
        failed = 0
        processed = 0

        for recipe in qs:
            processed += 1
            self.stdout.write(
                f"[{processed}/{total}] Recipe id={recipe.id} "
                f"title={recipe.smart_title()!r}"
            )

            # If nutrition is already fully present and we're not forcing,
            # skip to save API points.
            if self._has_full_nutrition(recipe) and not force:
                self.stdout.write("  - Nutrition already filled → skipped (no API call).")
                skipped += 1
                time.sleep(sleep)
                continue

            spoon_id = self._extract_spoon_id(recipe.external_id or "")
            if not spoon_id:
                self.stdout.write(
                    "  - Spoonacular token exists but ID couldn't be parsed; skipping."
                )
                skipped += 1
                time.sleep(sleep)
                continue

            self.stdout.write(f"  · Spoonacular id={spoon_id}")

            url = (
                f"https://api.spoonacular.com/recipes/{spoon_id}/information"
                f"?includeNutrition=true&apiKey={api_key}"
            )

            try:
                resp = requests.get(url, timeout=20)

                # Spoonacular uses 402 when you're out of points
                if resp.status_code == 402:
                    self.stderr.write(
                        self.style.ERROR(
                            "  ! Spoonacular returned 402 (likely out of points). "
                            "Stopping early."
                        )
                    )
                    break

                resp.raise_for_status()
                info = resp.json()
            except Exception as exc:
                failed += 1
                logger.exception(
                    "Failed to fetch nutrition for recipe %s (spoon_id=%s)",
                    recipe.id,
                    spoon_id,
                )
                self.stderr.write(
                    self.style.WARNING(
                        f"  ! Error fetching Spoonacular nutrition: {exc}"
                    )
                )
                time.sleep(sleep)
                continue

            nutrition = (info or {}).get("nutrition") or {}
            nutrients = nutrition.get("nutrients") or []

            def get_amount(name: str):
                # Spoonacular gives a list of nutrient dicts — we grab by name
                for n in nutrients:
                    if n.get("name") == name:
                        return n.get("amount")
                return None

            calories = get_amount("Calories")
            protein = get_amount("Protein")
            carbs = get_amount("Carbohydrates")
            fat = get_amount("Fat")
            sodium = get_amount("Sodium")

            # If nothing useful came back, skip quietly
            if (
                calories is None
                and protein is None
                and carbs is None
                and fat is None
                and sodium is None
            ):
                skipped += 1
                self.stdout.write("  - No usable nutrition returned; skipping.")
                time.sleep(sleep)
                continue

            # Transaction mainly so we don't partially update a recipe if something weird happens
            with transaction.atomic():
                if calories is not None:
                    try:
                        recipe.calories = int(round(calories))
                    except (TypeError, ValueError):
                        pass

                if protein is not None:
                    recipe.protein_g = protein
                if carbs is not None:
                    recipe.carbs_g = carbs
                if fat is not None:
                    recipe.fat_g = fat
                if sodium is not None:
                    recipe.sodium_mg = sodium

                recipe.save(
                    update_fields=[
                        "calories",
                        "protein_g",
                        "carbs_g",
                        "fat_g",
                        "sodium_mg",
                    ]
                )

            updated += 1
            self.stdout.write(
                self.style.SUCCESS(
                    f"  ✓ Nutrition updated: "
                    f"{recipe.calories or '-'} kcal, "
                    f"P={protein or '-'} g, C={carbs or '-'} g, "
                    f"F={fat or '-'} g, Na={sodium or '-'} mg"
                )
            )

            time.sleep(sleep)

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Processed {processed} recipe(s): "
                f"{updated} updated, {skipped} skipped, {failed} failed."
            )
        )
