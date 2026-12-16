from django.contrib import admin
from .models import (
    Recipe,
    Cuisine,
    Allergen,
    DietType,
    UserProfile,
    RecipeLike,
    Comment,
)

# Admin setup to make it easier to view/edit recipes and user preferences while testing


@admin.register(Cuisine)
class CuisineAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at", "updated_at")
    search_fields = ("name",)
    ordering = ("name",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(Allergen)
class AllergenAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at", "updated_at")
    search_fields = ("name",)
    ordering = ("name",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    # Keep the recipe list readable (title + key nutrition + created date)
    list_display = ("title", "cuisine", "calories", "created_at")
    list_filter = ("cuisine", "allergens")
    search_fields = ("title", "tags", "ingredients_text", "instructions_text")
    autocomplete_fields = ("cuisine",)
    filter_horizontal = ("allergens",)
    readonly_fields = ("created_at", "updated_at")
    ordering = ("title",)

    # Group fields so the admin page isn’t just one massive form
    fieldsets = (
        ("Basics", {"fields": ("title", "cuisine", "tags")}),
        ("Media", {"fields": ("image_url", "video_url")}),
        (
            "Nutrition",
            {
                "fields": ("calories", "protein_g", "carbs_g", "fat_g"),
                "classes": ("collapse",),
            },
        ),
        ("Content", {"fields": ("ingredients_text", "instructions_text")}),
        ("Allergens", {"fields": ("allergens",)}),
        (
            "Timestamps",
            {"fields": ("created_at", "updated_at"), "classes": ("collapse",)},
        ),
    )


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    # Useful overview of what a user picked on their profile
    list_display = (
        "user",
        "goal",
        "region_preference",
        "diabetic_friendly",
        "hypertensive_friendly",
    )
    search_fields = ("user__username", "user__first_name", "user__last_name")
    list_filter = (
        "goal",
        "region_preference",
        "diabetic_friendly",
        "hypertensive_friendly",
        "allergens",
        "diet_types",
    )
    filter_horizontal = ("diet_types", "allergens")


admin.site.register(DietType)
admin.site.register(RecipeLike)


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("recipe", "user", "rating", "created_at")
    list_filter = ("rating", "created_at")
    search_fields = ("text", "user__username", "recipe__title")
