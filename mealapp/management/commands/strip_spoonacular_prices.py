import re
from django.core.management.base import BaseCommand
from mealapp.models import Recipe


# Regex patterns Spoonacular often includes in recipe summaries
# (usually pricing info like "For $X per serving")
PRICE_PATTERNS = [
    # e.g. "For $3.83 per serving,"
    re.compile(r"\s*For\s+\$[0-9]+(\.[0-9]+)?\s+per\s+serving,?", re.IGNORECASE),

    # e.g. "For about $3 per serving,"
    re.compile(r"\s*For\s+about\s+\$[0-9]+(\.[0-9]+)?\s+(a\s+)?serving,?", re.IGNORECASE),

    # e.g. "Costs $4.12 per serving."
    re.compile(r"\s*Costs\s+\$[0-9]+(\.[0-9]+)?\s+per\s+serving\.?", re.IGNORECASE),

    # e.g. "and costs $4.12 per serving"
    re.compile(r"\s*and\s+costs\s+\$[0-9]+(\.[0-9]+)?\s+per\s+serving\.?", re.IGNORECASE),
]


def strip_price_text(text: str) -> str:
    """
    Remove Spoonacular-style pricing sentences from a recipe summary.
    """
    if not text:
        return text

    cleaned = text
    for pattern in PRICE_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)

    # Tidy up extra spaces left behind by the removals
    cleaned = " ".join(cleaned.split())
    return cleaned


class Command(BaseCommand):
    help = (
        "Strip Spoonacular price text (e.g. 'For $X per serving') "
        "from recipe summaries."
    )

    def handle(self, *args, **options):
        # Only look at recipes that even mention a dollar sign
        qs = Recipe.objects.filter(summary__icontains="$")
        total = qs.count()

        self.stdout.write(f"Found {total} recipe(s) containing price text.")

        updated = 0
        for recipe in qs:
            original = recipe.summary or ""
            cleaned = strip_price_text(original)

            # Only save if something actually changed
            if cleaned != original:
                recipe.summary = cleaned
                recipe.save(update_fields=["summary"])
                updated += 1
                self.stdout.write(
                    f"✔ Cleaned summary for: {recipe.smart_title()} (id={recipe.id})"
                )

        self.stdout.write(
            self.style.SUCCESS(f"Done. Updated {updated} recipe(s).")
        )
