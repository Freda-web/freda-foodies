from django.db import models
from django.urls import reverse
from django.conf import settings
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils.text import slugify
from django.templatetags.static import static
# Simple stopword set for smart_title() keyword picking
STOPWORDS = {
    "and",
    "or",
    "with",
    "the",
    "a",

    "an",
    "of",
    "in",
    "on",
    "for",
    "to",
}

# --------------------------------------------------------------------
# Embeddings (for search/recommender; sparse TF-IDF stored as JSON)
# --------------------------------------------------------------------
class RecipeEmbedding(models.Model):
    recipe = models.OneToOneField(
        "Recipe", on_delete=models.CASCADE, related_name="embedding"
    )
    vector = models.JSONField()  # {term: weight}
    norm = models.FloatField(default=1.0)
    built_at = models.DateTimeField(auto_now=True)
    version = models.CharField(max_length=20, default="v1")

    def __str__(self):
        recipe_id = getattr(self, "recipe_id", None)
        return f"Embedding({recipe_id or 'unsaved'})"


User = get_user_model()



class DietType(models.Model):
    """
    Extensible set of diet categories a user can follow (keto, vegan, etc).
    
    """
    name = models.CharField(max_length=50, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

class UserProfile(models.Model):

    # ----- REGION PREFERENCES -----
    REGION_CHOICES = [
        ("", "No preference"),
        ("africa", "Africa"),
        ("europe", "Europe"),
        ("asia", "Asia"),
        ("americas", "North & South America"),
        ("middle_east", "Middle East"),
    ]

    # ----- GOAL OPTIONS -----
    GOAL_CHOICES = [
        ("none", "No specific goal"),
        ("balanced", "Balanced"),
        ("weight_loss", "Weight loss"),
        ("weight_gain", "Weight gain"),
        ("low_carb", "Low carb"),
        ("high_protein", "High protein"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )

    goal = models.CharField(
        max_length=32,
        choices=GOAL_CHOICES,
        default="none",
        blank=True,
    )

    allergens = models.ManyToManyField("Allergen", blank=True)
    diet_types = models.ManyToManyField("DietType", blank=True)

    region_preference = models.CharField(
        max_length=32,
        choices=REGION_CHOICES,
        default="",
        blank=True,
        help_text="Helps us bias results toward a particular region.",
    )

    # ----- HEALTH FLAGS -----
    diabetic_friendly = models.BooleanField(default=False)
    hypertensive_friendly = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.username} profile"




# --------------------------------------------------------------------
# Base mixin
# --------------------------------------------------------------------
class TimeStampedModel(models.Model):
    """Abstract base with created/updated timestamps."""
    created_at = models.DateTimeField(auto_now_add=True, null=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, db_index=True)

    class Meta:
        abstract = True


# --------------------------------------------------------------------
# Taxonomy
# --------------------------------------------------------------------
class Cuisine(TimeStampedModel):
    name = models.CharField(max_length=100, unique=True)

    REGION_CHOICES = [
        ("", "No region"),
        ("africa", "Africa"),
        ("europe", "Europe"),
        ("asia", "Asia"),
        ("americas", "North & South America"),
        ("middle_east", "Middle East"),
    ]

    # NEW FIELD: connects each cuisine to a region
    region = models.CharField(
        max_length=32,
        choices=REGION_CHOICES,
        blank=True,
        default="",
        help_text="High-level region this cuisine belongs to.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Cuisine"
        verbose_name_plural = "Cuisines"

    def __str__(self):
        return self.name


class Allergen(TimeStampedModel):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Allergen"
        verbose_name_plural = "Allergens"

    def __str__(self):
        return self.name



class Recipe(TimeStampedModel):
    """
    Core recipe model used across the site.
    """

    # Allow blank to support legacy CSV rows without a clean name
    title = models.CharField(max_length=255, blank=True, default="")

    cuisine = models.ForeignKey(
        Cuisine,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recipes"
    )

    # Presentation
    image_url = models.URLField(max_length=2048, blank=True)
    image_file = models.ImageField(upload_to="recipes/", blank=True, null=True)
    image_attribution = models.CharField(max_length=255, blank=True)
    video_url = models.URLField(blank=True)
    tags = models.CharField(max_length=255, blank=True, help_text="Comma-separated tags")
    summary = models.TextField(blank=True)

    # Nutrition
    calories = models.PositiveIntegerField(null=True, blank=True)
    protein_g = models.FloatField(null=True, blank=True)
    carbs_g = models.FloatField(null=True, blank=True)
    fat_g = models.FloatField(null=True, blank=True)
    sodium_mg = models.FloatField(null=True, blank=True)

    # Content
    ingredients_text = models.TextField(blank=True)
    instructions_text = models.TextField(blank=True)

    # Allergens
    allergens = models.ManyToManyField(
        "Allergen",
        blank=True,
        related_name="recipes"
    )

    # Provenance
    source_name = models.CharField(max_length=100, blank=True)
    source_id = models.CharField(max_length=100, blank=True)
    source_url = models.URLField(blank=True)
    external_id = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["title"]),
            models.Index(fields=["cuisine"]),
            models.Index(fields=["-id"]),
        ]

    def __str__(self):
        name = (self.title or "").strip()
        return name or self.smart_title()

    def get_absolute_url(self):
        return reverse("recipe_detail", kwargs={"id": self.pk})


    @property
    def ingredients_list(self):
        """
        Return a cleaned list of ingredients from a CSV/newline/stringified-list.
        Safely handles:
          - 'a, b, c'
          - 'a\\nb\\nc'
          - "['a', 'b']" / ["a", "b"]
        """
        if not self.ingredients_text:
            return []

        raw = self.ingredients_text.replace("\r", "\n")
        parts = []

        parsed = None
        try:
            import json
            parsed = json.loads(raw)
        except Exception:
            try:
                import ast
                parsed = ast.literal_eval(raw)
            except Exception:
                parsed = None

        if isinstance(parsed, list):
            parts = [str(p).strip(" ,-'[]\"") for p in parsed if str(p).strip()]
        else:
            for chunk in raw.split("\n"):
                parts.extend(
                    [p.strip(" ,-'[]\"") for p in chunk.split(",") if p.strip()]
                )

        # De-dupe, keep order
        seen = set()
        result = []
        for p in parts:
            key = p.lower()
            if key not in seen:
                seen.add(key)
                result.append(p)
        return result

    def smart_title(self) -> str:
        """
        Build a readable title when self.title is blank.
        Example: 'Mexican Chili & Onion' or 'Italian Rotini, Broccoli & Olive'
        """
        # If we already have a proper title, just use it
        if (self.title or "").strip():
            return self.title.strip()

        cuisine = (self.cuisine.name if self.cuisine else "International").strip().title()

        def pick_keywords(items):
            picked = []
            for item in items:
                token = (item or "").strip()
                if not token:
                    continue
                first_word = token.split()[0].lower()
                if first_word.isalpha() and first_word not in STOPWORDS:
                    picked.append(token.title())
                if len(picked) == 3:
                    break
            return picked

        mains = pick_keywords(self.ingredients_list)
        if not mains:
            return f"{cuisine} Chef’s Choice"
        if len(mains) == 1:
            return f"{cuisine} {mains[0]}"
        if len(mains) == 2:
            return f"{cuisine} {mains[0]} & {mains[1]}"
        return f"{cuisine} {mains[0]}, {mains[1]} & {mains[2]}"

    def placeholder_image(self) -> str:
        """
        Cuisine-specific placeholder under /static/mealapp/placeholders/.
        Falls back to defaultif a cuisine-specific image isn't present.
        """
        slug = slugify(self.cuisine.name if self.cuisine else "default")
        path = f"mealapp/placeholders/{slug}.jpg"
        return static(path)

    @property
    def image_src(self) -> str:
        """
        Preferred image source for templates.

        Order:
        1. Locally stored image_file
        2. Remote image_url (e.g., Edamam)
        3. Cuisine-based placeholder
        """
        if self.image_file:
            try:
                return self.image_file.url
            except ValueError:
                pass

        if self.image_url:
            return self.image_url

        return self.placeholder_image()




# --------------------------------------------------------------------
# Social: Likes, Saved (Favorites), Comments
# --------------------------------------------------------------------
class RecipeLike(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recipe_likes"
    )
    recipe = models.ForeignKey(
        Recipe, on_delete=models.CASCADE, related_name="likes"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "recipe"], name="unique_like_per_user_recipe"
            )
        ]

    def __str__(self):
        return f"{self.user} ♥ {self.recipe}"


class SavedRecipe(models.Model):
    """Bookmark/saved recipes."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_recipes"
    )
    recipe = models.ForeignKey(
        Recipe, on_delete=models.CASCADE, related_name="saved_by"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "recipe"], name="unique_save_per_user_recipe"
            )
        ]

    def __str__(self):
        return f"{self.user} saved {self.recipe}"


class Comment(models.Model):
    recipe = models.ForeignKey(
        Recipe, on_delete=models.CASCADE, related_name="comments"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recipe_comments"
    )
    text = models.TextField()
    rating = models.PositiveSmallIntegerField(
        blank=True, null=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="Optional star rating from 1–5"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipe", "-created_at"]),
        ]

    def __str__(self):
        return f"Comment by {self.user} on {self.recipe}"


# --------------------------------------------------------------------
# Meal planning
# --------------------------------------------------------------------
MEAL_TYPES = (
    ("breakfast", "Breakfast"),
    ("lunch", "Lunch"),
    ("dinner", "Dinner"),
    ("snack", "Snack"),
)


class MealPlan(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="meal_plans"
    )
    start_date = models.DateField(help_text="Week start (e.g., Monday)")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "start_date"], name="unique_mealplan_per_user_week"
            )
        ]

    def __str__(self):
        return f"{self.user} · {self.start_date}"


class MealPlanItem(models.Model):
    meal_plan = models.ForeignKey(
        MealPlan, on_delete=models.CASCADE, related_name="items"
    )
    date = models.DateField(db_index=True)
    meal_type = models.CharField(max_length=20, choices=MEAL_TYPES)
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["meal_plan", "date", "meal_type"],
                name="unique_slot_per_mealplan",
            )
        ]

    def __str__(self):
        return f"{self.date} {self.meal_type}: {self.recipe}"
