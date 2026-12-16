from django.apps import AppConfig


class MealappConfig(AppConfig):
    # Use BigAutoField for IDs (Django default for newer projects)
    default_auto_field = "django.db.models.BigAutoField"

    # App name (must match the folder name)
    name = "mealapp"

    # Friendly name shown in the Django admin
    verbose_name = "Meal Planner & Recipes"

    def ready(self):
        """
        Runs when Django starts up.

        Right now there’s nothing special to do here, but this is where
        signals or other startup code would go if the project grows.
        """
        pass
