# mealapp/management/commands/auto_tag_health.py

from django.core.management.base import BaseCommand
from mealapp.models import Recipe


class Command(BaseCommand):
    
    # - scans text fields (summary / ingredients / tags)
    # - looks for simple keyword signals
    # - appends "diabetic" or "hypertensive" into Recipe.tags

    help = "Auto-tag recipes as diabetic / hypertensive friendly based on labels/nutrition."

    def handle(self, *args, **options):
        
        # they show how many recipes were updated by this command.
        dia_count = 0
        hyp_count = 0

        # Loop through every recipe in the database.
        
        for r in Recipe.objects.all():
            changed = False  # track whether THIS recipe was updated

            # Normalise text to lowercase so keyword checks are case-insensitive.
            # Defensive defaults avoid crashes when fields are null/blank.
            tags = (r.tags or "").lower()
            summary = (r.summary or "").lower()
            ingredients = (r.ingredients_text or "").lower()

            # ---------------- DIABETIC TAG RULE ----------------
        
            # - "low sugar"
            # - "sugar-conscious"
            # - "diabetic"
            #
            # If any of these appear in summary or ingredients, add "diabetic"
            # to the tags field (if it’s not already present).
            if (
                "low sugar" in summary
                or "sugar-conscious" in summary
                or "diabetic" in summary
                or "low sugar" in ingredients
            ):
                # Avoid duplicating the word "diabetic" in tags.
                if "diabetic" not in tags:
                    # Append new tag to existing tags string.
                    # strip(", ") removes leading/trailing commas/spaces.
                    r.tags = (r.tags + ", diabetic").strip(", ")
                    changed = True
                    dia_count += 1

            # -------------- HYPERTENSIVE TAG RULE --------------
            # Heuristic signals (keyword-based):
            # - "low sodium"
            # - "reduced sodium"
            # - "heart-healthy"
            # - "low salt"
            #
            # If triggered, adds "hypertensive" into tags (if not already present).
            if (
                "low sodium" in summary
                or "reduced sodium" in summary
                or "heart-healthy" in summary
                or "low salt" in ingredients
            ):
                if "hypertensive" not in tags:
                    r.tags = (r.tags + ", hypertensive").strip(", ")
                    changed = True
                    hyp_count += 1

            if changed:
                r.save(update_fields=["tags"])

        # Final output for the terminal 
        self.stdout.write(
            self.style.SUCCESS(
                f"Tagging complete. Diabetic tagged: {dia_count}, Hypertensive tagged: {hyp_count}"
            )
        )
