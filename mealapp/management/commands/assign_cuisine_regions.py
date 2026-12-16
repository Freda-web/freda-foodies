# mealapp/management/commands/assign_cuisine_regions.py

from django.core.management.base import BaseCommand
from mealapp.models import Cuisine


class Command(BaseCommand):
    help = "Auto-assign Cuisine.region based on cuisine name."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print proposed changes without saving them.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]

        # Exact-name mapping (keys must be lower-case)
        direct_map = {
            # Africa
            "african": "africa",
            "nigerian": "africa",
            "moroccan": "africa",
            "ethiopian": "africa",

            # Europe
            "british": "europe",
            "french": "europe",
            "greek": "europe",
            "italian": "europe",
            "spanish": "europe",
            "irish": "europe",
            "russian": "europe",
            "nordic": "europe",
            "eastern europe": "europe",
            "central europe": "europe",
            "mediterranean": "europe",

            # Asia
            "asian": "asia",
            "chinese": "asia",
            "indian": "asia",
            "japanese": "asia",
            "thai": "asia",
            "korean": "asia",
            "vietnamese": "asia",
            "filipino": "asia",
            "south east asian": "asia",

            # Americas
            "american": "americas",
            "central american": "americas",
            "south american": "americas",
            "mexican": "americas",
            "brazilian": "americas",
            "caribbean": "americas",
            "cajun_creole": "americas",
            "cajun": "americas",
            "creole": "americas",
            "southern_us": "americas",

            # Middle East
            "middle eastern": "middle_east",
            "jewish": "middle_east",

            # Intentionally left blank
            "world": "",
        }

        updated = 0          # actually saved
        would_update = 0     # detected changes (dry-run safe)
        skipped = 0

        self.stdout.write(self.style.NOTICE("Scanning cuisines…"))

        for cuisine in Cuisine.objects.all().order_by("name"):
            original_region = cuisine.region
            name = (cuisine.name or "").strip().lower()
            new_region = ""

            # 1) Exact match
            if name in direct_map:
                new_region = direct_map[name]
            else:
                # 2) Heuristic fallback
                if "africa" in name:
                    new_region = "africa"
                elif "europe" in name:
                    new_region = "europe"
                elif "mediterranean" in name:
                    new_region = "europe"
                elif any(k in name for k in [
                    "chinese", "indian", "asian", "thai",
                    "korean", "japanese", "vietnamese", "filipino"
                ]):
                    new_region = "asia"
                elif any(k in name for k in [
                    "american", "mexican", "caribbean",
                    "brazilian", "cajun", "creole", "southern"
                ]):
                    new_region = "americas"
                elif any(k in name for k in [
                    "middle east", "middle eastern", "lebanese", "turkish"
                ]):
                    new_region = "middle_east"

            
            if new_region == original_region:
                skipped += 1
                continue

            would_update += 1

            self.stdout.write(
                f"- {cuisine.name!r}: {original_region or 'NONE'} → {new_region or 'NONE'}"
            )

            if not dry_run:
                cuisine.region = new_region
                cuisine.save(update_fields=["region"])
                updated += 1

        # Summary
        if dry_run:
            self.stdout.write(self.style.WARNING(
                f"Dry run complete. Would update {would_update} cuisine(s); {skipped} unchanged."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"Done. Updated {updated} cuisine(s); {skipped} unchanged."
            ))
