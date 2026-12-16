# mealapp/urls.py

from django.urls import path
from . import views

urlpatterns = [
    # Landing + basic info pages
    path("", views.landing_view, name="landing"),
    path("home/", views.index_view, name="index"),
    path("about/", views.about_view, name="about"),
    path("privacy/", views.privacy_view, name="privacy"),
    path("terms/", views.terms_view, name="terms"),

    # Auth
    path("register/", views.register_view, name="register"),

    # Recipes (list + detail)
    # main route name used across the project
    path("recipes/", views.recipe_list, name="recipe_list"),
    # small alias so older templates don't break
    path("recipes/", views.recipe_list, name="recipes"),

    path("recipes/<int:id>/", views.recipe_detail, name="recipe_detail"),

    # Like / save / comment actions (these names match the templates)
    path("recipes/<int:id>/like/", views.toggle_like, name="toggle_like"),
    path("recipes/<int:id>/save/", views.toggle_save, name="toggle_save"),
    path("recipes/<int:id>/comment/", views.add_comment, name="add_comment"),

    # Profile / dashboard
    path("me/", views.me, name="me"),
    path("profile/", views.profile, name="profile"),

    # Meal planning placeholders (feature is off, but the URLs still need to exist)
    path("plan/preview/", views.plan_preview, name="plan_preview"),
    path("plan/apply/", views.plan_apply, name="plan_apply"),
    path("plan/weekly/", views.plan_view_current, name="weekly_plan"),
]
