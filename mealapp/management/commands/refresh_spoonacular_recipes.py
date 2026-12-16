# mealapp/management/commands/refresh_spoonacular_recipes.py

from typing import Optional

from django.core.management.base import BaseCommand

from mealapp.models import Recipe
from mealapp.services.spoonacular_api import (
    get_recipe_information,
    create_or_update_recipe_from_spoonacular,
)


class Command(BaseCommand):
    help = (
        "Refresh Spoonacular-backed Recipe rows so their summary, ingredients, "
        "and instructions follow the normalised structure used in the app."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=100,
            help="Max number of incomplete recipes to refresh in one run (default: 100).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Check Spoonacular responses and show what would change (no saves).",
        )

    def _extract_spoon_id(self, external_id: str) -> Optional[int]:
        """
        Pull the first 'spoonacular:<id>' token from external_id.
        external_id may look like: 'edamam:xyz; spoonacular:12345'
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

    def _is_already_normalised(self, recipe: Recipe) -> bool:
        """
        Quick check so already-structured recipes can be skipped.

        A recipe counts as "normalised enough" if:
        - summary exists
        - instructions_text exists
        - ingredients_list has something OR ingredients_text is filled
        """
        summary = (recipe.summary or "").strip()
        instructions = (getattr(recipe, "instructions_text", "") or "").strip()

        ingredients_list = getattr(recipe, "ingredients_list", None)
        ingredients_text = (getattr(recipe, "ingredients_text", "") or "").strip()

        has_summary = bool(summary)
        has_instructions = bool(instructions)
        has_ingredients = bool(ingredients_list) or bool(ingredients_text)

        return has_summary and has_instructions and has_ingredients

    def handle(self, *args, **options):
        limit = options["limit"]
        dry_run = options["dry_run"]

        qs = Recipe.objects.filter(external_id__icontains="spoonacular:").order_by("-id")

        total_candidates = qs.count()
        self.stdout.write(
            self.style.NOTICE(
                f"Found {total_candidates} Spoonacular-backed recipe(s). "
                f"Refreshing up to {limit} incomplete ones (already-normalised rows will be skipped)."
            )
        )

        refreshed = 0
        skipped_complete = 0
        skipped_missing_id = 0
        errors = 0
        checked = 0  # how many *incomplete* recipes we've actively processed

        for recipe in qs:
            if checked >= limit:
                break

            if self._is_already_normalised(recipe):
                self.stdout.write(f"[{recipe.id}] Already normalised → skipped.")
                skipped_complete += 1
                continue

            checked += 1
            self.stdout.write(
                f"[{checked}] Refreshing recipe id={recipe.id} title={recipe.smart_title()!r}"
            )

            spoon_id = self._extract_spoon_id(recipe.external_id or "")
            if not spoon_id:
                self.stdout.write("  - No valid Spoonacular id found in external_id → skipped.")
                skipped_missing_id += 1
                continue

            self.stdout.write(f"  · Spoonacular id={spoon_id}")

            if dry_run:
                try:
                    _ = get_recipe_information(spoon_id)
                except Exception as exc:
                    self.stderr.write(
                        self.style.WARNING(
                            f"  ! Spoonacular fetch failed (dry-run): {exc}"
                        )
                    )
                    errors += 1
                    continue

                self.stdout.write(
                    "  (dry-run) Would refresh: summary + ingredients + instructions."
                )
                refreshed += 1
                continue

            try:
                info = get_recipe_information(spoon_id)
                _, created = create_or_update_recipe_from_spoonacular(info)
            except Exception as exc:
                msg = str(exc)
                if "402" in msg or "SPOONACULAR_QUOTA_EXCEEDED" in msg:
                    self.stderr.write(
                        self.style.ERROR("  ! Spoonacular quota exceeded → stopping early.")
                    )
                    errors += 1
                    break

                self.stderr.write(
                    self.style.WARNING(f"  ! Error normalising from Spoonacular: {exc}")
                )
                errors += 1
                continue

            if created:
                self.stdout.write(self.style.SUCCESS("  ✓ Created a new recipe (unexpected, but OK)."))
            else:
                self.stdout.write(self.style.SUCCESS("  ✓ Refreshed from Spoonacular payload."))
            refreshed += 1

        self.stdout.write(
            self.style.SUCCESS(
                "Done. "
                f"Refreshed {refreshed}, "
                f"skipped {skipped_complete} already-normalised, "
                f"skipped {skipped_missing_id} missing token(s), "
                f"errors: {errors}."
            )
        )
