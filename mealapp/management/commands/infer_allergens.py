# mealapp/management/commands/infer_allergens.py

from django.core.management.base import BaseCommand
from django.db import transaction
from contextlib import nullcontext
import re

from mealapp.models import Recipe, Allergen


# ---------------------------------------------------------------------
# Keyword → Allergen name mapping (UK top 14)
# Keys are lower-case substrings looked for inside each ingredient line.
# Values must match Allergen.name exactly in your database.
KEYWORD_TO_ALLERGEN = {
    
}



class _DryRunRollback(Exception):
    """Internal signal to roll back the transaction for dry-run mode."""


class Command(BaseCommand):
    help = "Infer UK-14 allergen flags for recipes based on their ingredients_text."

    def add_arguments(self, parser):
        parser.add_argument(
            "--only-missing",
            action="store_true",
            help="Only process recipes that currently have no allergens set.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Simulate changes and roll everything back at the end.",
        )
        parser.add_argument(
            "--verbose",
            action="store_true",
            help="Print per-recipe allergen assignments.",
        )

    def handle(self, *args, **options):
        only_missing = options["only_missing"]
        dry_run = options["dry_run"]
        verbose = options["verbose"]

        qs = Recipe.objects.all()
        if only_missing:
            qs = qs.filter(allergens__isnull=True).distinct()

        total = qs.count()
        self.stdout.write(f"Scanning {total} recipes…")

        # Ensures all required Allergen rows exist
        target_names = set(KEYWORD_TO_ALLERGEN.values())
        existing = {a.name: a for a in Allergen.objects.filter(name__in=target_names)}

        for name in target_names:
            if name not in existing:
                obj, _ = Allergen.objects.get_or_create(name=name)
                existing[name] = obj

        # Precompile matchers:
        # - Convert "egg " and "soy " style keys into word-boundary matches
        matchers = []
        for keyword, allergen_name in KEYWORD_TO_ALLERGEN.items():
            kw = keyword.lower()

            # If keyword ends with a space, treat it as "whole word" intent
            # e.g. "egg " should match "egg", "egg,", "egg." but not "eggplant"
            if kw.endswith(" "):
                base = re.escape(kw.strip())
                pattern = re.compile(rf"\b{base}\b", re.IGNORECASE)
                matchers.append(("regex", pattern, allergen_name))
            else:
                matchers.append(("substr", kw, allergen_name))

        # Use a transaction for dry-run so we can roll back
        ctx_manager = transaction.atomic if dry_run else nullcontext

        added_for_recipes = 0
        total_links_created = 0

        try:
            with ctx_manager():
                for recipe in qs:
                    ingredients = recipe.ingredients_list
                    if not ingredients:
                        continue

                    found_names = set()

                    for raw in ingredients:
                        text = (raw or "").lower()

                        for kind, needle, allergen_name in matchers:
                            if kind == "substr":
                                if needle in text:
                                    found_names.add(allergen_name)
                            else:
                                # regex whole-word matcher
                                if needle.search(text):
                                    found_names.add(allergen_name)

                    if not found_names:
                        continue

                    existing_ids = set(recipe.allergens.values_list("id", flat=True))
                    new_allergen_objs = [
                        existing[name]
                        for name in found_names
                        if existing[name].id not in existing_ids
                    ]

                    if not new_allergen_objs:
                        continue

                    recipe.allergens.add(*new_allergen_objs)
                    added_for_recipes += 1
                    total_links_created += len(new_allergen_objs)

                    if verbose:
                        added_labels = ", ".join(sorted(a.name for a in new_allergen_objs))
                        self.stdout.write(
                            f"[{recipe.id}] {recipe.smart_title()} → +{added_labels}"
                        )

                self.stdout.write(
                    f"\nDone. Updated {added_for_recipes} recipe(s); "
                    f"created {total_links_created} allergen link(s)."
                )

                if dry_run:
                    # Roll back cleanly 
                    raise _DryRunRollback()

        except _DryRunRollback:
            self.stdout.write(self.style.WARNING("Dry-run mode: rolled back all changes (DB unchanged)."))
