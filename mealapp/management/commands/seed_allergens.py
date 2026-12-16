from django.core.management.base import BaseCommand
from mealapp.models import Allergen

# The standard 14 UK/EU allergens commonly listed on food packaging
UK_14 = [
    "Celery",
    "Cereals containing gluten",
    "Crustaceans",
    "Eggs",
    "Fish",
    "Lupin",
    "Milk",
    "Molluscs",
    "Mustard",
    "Peanuts",
    "Sesame",
    "Soybeans",
    "Sulphur dioxide and sulphites",
    "Tree nuts",
]


class Command(BaseCommand):
    help = "Seed the standard UK 14 food allergens into the Allergen table."

    def handle(self, *args, **kwargs):
        created = 0

        for name in UK_14:
            _, was_created = Allergen.objects.get_or_create(name=name)
            created += int(was_created)

        total = Allergen.objects.count()

        self.stdout.write(
            self.style.SUCCESS(
                f"Allergen seeding complete. New: {created}. Total in database: {total}"
            )
        )
