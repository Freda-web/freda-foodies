from datetime import date, timedelta
from urllib.parse import urlencode
from django.db.models import Prefetch, prefetch_related_objects


from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth import views as auth_views
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q, Count, Avg
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .forms import (
    RegistrationForm,
    CommentForm,
    ProfileForm,
    RecipeFilterForm,
    EmailOrUsernameAuthenticationForm,
)
from .models import (
    Recipe,
    Cuisine,
    Allergen,
    RecipeLike,
    SavedRecipe,
    Comment,
    MealPlan,
    MealPlanItem,
    UserProfile,
)
from .services.recommender import similar_recipes, user_recommendations
from .services.plan import generate_and_save_weekly_plan


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------


def _chunked(iterable, size=900):
    """
    Splits a big list into smaller lists.
    I use this mainly to avoid DB parameter limits when doing large exclude() queries.
    """
    buf = []
    for x in iterable:
        buf.append(x)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


# Keyword lists used for quick diet filtering (based on ingredients_text)
MEAT_WORDS = [
    "beef",
    "pork",
    "bacon",
    "sausage",
    "ham",
    "lamb",
    "veal",
    "turkey",
    "chicken",
    "duck",
    "mince",
    "ground beef",
    "steak",
    "prosciutto",
]

FISH_WORDS = [
    "fish",
    "salmon",
    "tuna",
    "cod",
    "trout",
    "prawns",
    "shrimp",
    "crab",
    "mussels",
    "sardines",
    "anchovies",
]

DAIRY_EGG_WORDS = [
    "milk",
    "cheese",
    "butter",
    "yogurt",
    "yoghurt",
    "cream",
    "parmesan",
    "mozzarella",
    "egg",
    "eggs",
    "mayonnaise",
]

NOT_KETO = [
    # STARCHES & GRAINS
    "rice", "brown rice", "white rice",
    "noodle", "noodles", "ramen", "udon", "soba", "vermicelli",
    "bibim", "bibim-myun", "myun", "mein", "lo mein", "chow mein",
    "spaghetti", "pasta", "lasagna", "macaroni", "penne", "linguine",
    "quinoa", "barley", "oats", "oatmeal", "porridge", "couscous",
    "bulgur", "semolina", "farro", "millet",

    # BREADS & WHEAT PRODUCTS
    "bread", "loaf", "baguette",
    "wrap", "tortilla", "flatbread", "naan", "chapati", "pita",
    "breadcrumbs", "flour", "batter", "pastry", "bun", "roll",

    # STARCHY VEGETABLES
    "potato", "potatoes", "french fries", "chips",
    "yam", "yams", "sweet potato", "plantain", "cassava",

    # SUGARS & SWEETENERS
    "sugar", "brown sugar", "honey", "maple syrup", "agave",
    "molasses", "caramel", "syrup",

    # HIGH-CARB SAUCES (common in a lot of recipes)
    "ketchup", "sweet chili", "teriyaki", "hoisin", "gochujang",

    # FRUITS (most are higher carb)
    "banana", "pineapple", "mango", "grape", "apple", "pear",
    "orange", "peach", "nectarine", "papaya", "plum",

    # LEGUMES
    "beans", "kidney beans", "black beans", "chickpeas",
    "lentils", "peas", "soybeans", "edamame",

    # SWEETENED DAIRY
    "sweetened", "condensed milk", "evaporated milk",

    # MISC
    "corn", "sweetcorn", "polenta",
]



# ---------------------------------------------------------------------
# Landing / Home / Static pages
# ---------------------------------------------------------------------


def landing_view(request):
    """Public landing page (guests only)."""

    # If someone is already logged in, just send them to the recipe list
    if request.user.is_authenticated:
        return redirect("recipe_list")

    recipes = (
        Recipe.objects.annotate(like_count=Count("likes"))
        .prefetch_related(
            Prefetch(
                "comments",
                queryset=Comment.objects.select_related("user").order_by("-created_at"),
            )
        )[:3]
    )

    return render(request, "mealapp/landing.html", {"recipes": recipes})


def index_view(request):
    """
    Simple homepage: show a small set of recent recipes.
    It’s basically a quick preview before the full /recipes/ page.
    """
    recipes = Recipe.objects.order_by("-id")[:9]
    return render(request, "mealapp/index.html", {"recipes": recipes})


def about_view(request):
    return render(request, "mealapp/about.html")


def privacy_view(request):
    return render(request, "mealapp/privacy.html")


def terms_view(request):
    return render(request, "mealapp/terms.html")


# ---------------------------------------------------------------------
# Authentication: register / login (email-or-username) / logout
# ---------------------------------------------------------------------





def register_view(request):
    
    if request.user.is_authenticated:
        return redirect("recipe_list")

    if request.method == "POST":
        form = RegistrationForm(request.POST)

        if form.is_valid():
            try:
                with transaction.atomic():
                    user = form.save(commit=False)
                    user.username = user.username.strip()
                    user.email = user.email.strip().lower()
                    user.first_name = (user.first_name or "").strip().title()
                    user.last_name = (user.last_name or "").strip().title()
                    user.save()

                login(request, user, backend="django.contrib.auth.backends.ModelBackend")

                messages.success(request, "Welcome! Your account has been created.")

               
                return redirect("recipe_list")

            except IntegrityError:
                form.add_error("username", "That username is already taken.")

       

    else:
        form = RegistrationForm()

    return render(request, "mealapp/register.html", {"form": form})


class EmailOrUsernameLoginView(auth_views.LoginView):
    """
    Login view that lets users sign in using either email or username.
    Uses a custom form + auth backend.
    """

    template_name = "mealapp/login.html"
    authentication_form = EmailOrUsernameAuthenticationForm

    def form_valid(self, form):
        # After login, show a friendly message
        response = super().form_valid(form)
        user = self.request.user
        display_name = (
            getattr(user, "first_name", "")
            or getattr(user, "username", "")
            or str(user)
        )
        messages.success(self.request, f"Welcome back, {display_name}!")
        return response

    def get_success_url(self):
        """
        After login:
          - use ?next= if it exists,
          - otherwise go to the profile dashboard.
        """
        redirect_to = self.get_redirect_url()
        if redirect_to:
            return redirect_to
        return reverse("profile")


def logout_view(request):
    """
    Logs the user out and sends them back to the landing page.
    This uses GET because the navbar links directly to /logout/.
    """
    if request.user.is_authenticated:
        logout(request)
        messages.info(request, "You’ve been signed out.")
    return redirect("landing")


# ---------------------------------------------------------------------
# Recipes: list + detail
# ---------------------------------------------------------------------





def recipe_list(request):
    """
    Main recipe page.

    Two ways this view is used:
    1) Normal explore/browse mode:
       - uses whatever the user types/chooses in the filter form.
    2) "Filter meals for me" (from profile):
       - ignores free-text searching
       - uses ONLY saved UserProfile preferences:
         goal, region, diet type (max 1), allergens to avoid, and health flags.
    """

    # Add some useful stats for the UI (likes + average rating)
    qs = Recipe.objects.select_related("cuisine").annotate(
        like_count=Count("likes", distinct=True),
        avg_rating=Avg("comments__rating"),
    )

    form = RecipeFilterForm(request.GET or None)

    # Did this request come from the profile button?
    from_profile = request.GET.get("from_profile") == "1"

    # Load profile if user is logged in (used for personalised mode)
    profile = None
    if request.user.is_authenticated:
        try:
            profile = (
                UserProfile.objects
                .select_related("user")
                .prefetch_related("diet_types", "allergens")
                .get(user=request.user)
            )
        except UserProfile.DoesNotExist:
            profile = None

    # Guests can browse normally, but personalised filters are locked to logged-in users
    if not request.user.is_authenticated and request.GET:
        if any(
            request.GET.get(param)
            for param in [
                "q",
                "cuisine",
                "goal",
                "exclude_allergens",
                "max_calories",
                "min_protein",
                "order_by",
                "region",
                "diabetic_friendly",
                "hypertensive_friendly",
                "diet_type",
                "from_profile",
            ]
        ):
            messages.info(request, "Please log in to personalise your filters.")
            return redirect("login")

    if form.is_valid():
        # -----------------------
        # 1) Start with explore-mode values from the form
        # -----------------------
        q = (form.cleaned_data.get("q") or "").strip()
        cuisine = form.cleaned_data.get("cuisine")
        exclude_allergens = form.cleaned_data.get("exclude_allergens")
        max_calories = form.cleaned_data.get("max_calories")
        min_protein = form.cleaned_data.get("min_protein")
        goal = form.cleaned_data.get("goal")
        region = form.cleaned_data.get("region")
        order_by = (form.cleaned_data.get("order_by") or "").strip()
        diabetic_friendly = form.cleaned_data.get("diabetic_friendly")
        hypertensive_friendly = form.cleaned_data.get("hypertensive_friendly")

        # Diet types passed in query string (explore mode)
        raw_diet_types = request.GET.getlist("diet_type")
        diet_types = {d.strip().lower() for d in raw_diet_types if d.strip()}

        # --------------------------------------------------
        # 2) If we’re coming from profile, override with saved preferences
        # --------------------------------------------------
        if from_profile and request.user.is_authenticated:
            if not profile:
                messages.info(
                    request,
                    "Please save your preferences first before using 'Filter meals for me'.",
                )
                return redirect("profile")

            # For personalised filtering, ignore free-text search
            q = ""

            # Pull goal + region from profile
            goal = profile.goal or ""
            region = profile.region_preference or ""

            # Pull allergens + health flags from profile
            exclude_allergens = profile.allergens.all()
            diabetic_friendly = profile.diabetic_friendly
            hypertensive_friendly = profile.hypertensive_friendly

            # Convert DietType display names into the internal slugs used here
            diet_slugs = set()
            for name in profile.diet_types.values_list("name", flat=True):
                key = (name or "").strip().lower()
                key_norm = key.replace("-", " ").strip()

                if key_norm in ("keto", "low carb"):
                    diet_slugs.add("keto")
                elif key_norm == "balanced":
                    diet_slugs.add("balanced")  # doesn't apply extra filtering
                elif key_norm in ("dairy free", "dairy-free"):
                    diet_slugs.add("dairy_free")
                elif key_norm in ("gluten free", "gluten-free"):
                    diet_slugs.add("gluten_free")
                elif key_norm == "vegan":
                    diet_slugs.add("vegan")
                elif key_norm == "vegetarian":
                    diet_slugs.add("vegetarian")
                elif key_norm == "pescatarian":
                    diet_slugs.add("pescatarian")

            diet_types = diet_slugs

            # Reset explore-only filters so profile mode stays consistent
            cuisine = None
            max_calories = None
            min_protein = None
            order_by = ""

        # --------------------------------------------------
        # 3) Apply filters (whether explore mode or profile mode)
        # --------------------------------------------------

        # ---------- TEXT SEARCH ----------
        if q:
            if "," in q:
                # "chicken, rice" style search = must contain ALL tokens
                tokens = [t.strip() for t in q.split(",") if t.strip()]
                for t in tokens:
                    qs = qs.filter(ingredients_text__icontains=t)
            else:
                qs = qs.filter(
                    Q(title__icontains=q)
                    | Q(ingredients_text__icontains=q)
                    | Q(tags__icontains=q)
                    | Q(summary__icontains=q)
                )

        # ---------- CUISINE ----------
        if cuisine:
            qs = qs.filter(cuisine=cuisine)

        # ---------- EXCLUDE ALLERGENS ----------
        if exclude_allergens:
            if hasattr(exclude_allergens, "values_list"):
                ids = list(exclude_allergens.values_list("id", flat=True))
            else:
                ids = [int(x) for x in exclude_allergens]
            for chunk in _chunked(ids, size=900):
                qs = qs.exclude(allergens__in=chunk)

        # ---------- SIMPLE NUTRITION FILTERS ----------
        if max_calories is not None:
            qs = qs.filter(calories__lte=max_calories)

        if min_protein is not None:
            qs = qs.filter(protein_g__gte=min_protein)

        # ---------- GOAL FILTERS ----------
        if goal == "low_carb":
            # Macro rule
            qs = qs.filter(carbs_g__isnull=False, carbs_g__lte=30)
            # Extra guard: remove obvious starchy dishes
            for word in ["rice", "noodles", "pasta", "bread", "potato", "potatoes", "corn"]:
                qs = qs.exclude(ingredients_text__icontains=word)

        elif goal == "high_protein":
            qs = qs.filter(protein_g__isnull=False, protein_g__gte=25)

        elif goal == "weight_loss":
            qs = qs.filter(calories__isnull=False, calories__lte=500)

        elif goal == "weight_gain":
            qs = qs.filter(calories__isnull=False, calories__gte=600)

        elif goal == "balanced":
            qs = qs.filter(
                calories__isnull=False,
                calories__gte=400,
                calories__lte=700,
            )

        if region:
            qs = qs.filter(cuisine__region=region)

        # ---------- DIET TYPES ----------
        # Keto: apply strict carb cap + block obvious high-carb ingredients
        if "keto" in diet_types:
            qs = qs.filter(
                carbs_g__isnull=False,
                carbs_g__lte=20,
            )
            for word in NOT_KETO:
                qs = qs.exclude(ingredients_text__icontains=word)

        # Vegan: filter out meat/fish/dairy/eggs by keyword
        if "vegan" in diet_types:
            for word in MEAT_WORDS + FISH_WORDS + DAIRY_EGG_WORDS:
                qs = qs.exclude(ingredients_text__icontains=word)

        # Vegetarian: filter out meat + fish keywords
        if "vegetarian" in diet_types:
            for word in MEAT_WORDS + FISH_WORDS:
                qs = qs.exclude(ingredients_text__icontains=word)

        # Pescatarian: remove meat keywords, but make sure there's at least some fish keyword
        if "pescatarian" in diet_types:
            for word in MEAT_WORDS:
                qs = qs.exclude(ingredients_text__icontains=word)
            fish_q = Q()
            for word in FISH_WORDS:
                fish_q |= Q(ingredients_text__icontains=word)
            qs = qs.filter(fish_q)

        if "dairy_free" in diet_types:
            for word in DAIRY_EGG_WORDS:
                qs = qs.exclude(ingredients_text__icontains=word)

        if "gluten_free" in diet_types:
            for word in ["wheat", "barley", "rye", "pasta", "breadcrumbs", "flour"]:
                qs = qs.exclude(ingredients_text__icontains=word)

        # ---------- HEALTH FLAGS ----------
        if diabetic_friendly:
            qs = qs.filter(
                carbs_g__isnull=False,
                carbs_g__lte=40,
            )

        if hypertensive_friendly:
            qs = qs.filter(
                sodium_mg__isnull=False,
                sodium_mg__lte=600,
            )

        # ---------- ORDERING ----------
        allowed_ordering = {
            "-id",
            "id",
            "title",
            "-title",
            "calories",
            "-calories",
            "protein_g",
            "-protein_g",
            "carbs_g",
            "-carbs_g",
            "fat_g",
            "-fat_g",
            "-like_count",
            "like_count",
            "avg_rating",
            "-avg_rating",
        }

        if order_by in allowed_ordering:
            qs = qs.order_by(order_by)
        else:
            qs = qs.order_by("-like_count", "-id")
    else:
        # If form is invalid (or first load), just show most liked first
        qs = qs.order_by("-like_count", "-id")

    qs = qs.distinct()

    # Quick flag for "no results" UI
    no_results = not qs.exists()

    # ---------- PAGINATION ----------
    paginator = Paginator(qs, 24)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    # ---------- PREFETCH ALLERGENS + COMMENTS ----------
    prefetch_related_objects(
        page_obj.object_list,
        "allergens",
        Prefetch(
            "comments",
            queryset=Comment.objects.select_related("user").order_by("-created_at"),
        ),
    )

    # ---------- USER ALLERGEN MATCH (for badges/warnings in template) ----------
    user_allergen_ids = set()
    if profile:
        user_allergen_ids = set(profile.allergens.values_list("id", flat=True))

    if user_allergen_ids:
        for r in page_obj.object_list:
            matches = r.allergens.filter(id__in=user_allergen_ids)
            r.has_user_allergen = matches.exists()
            r.user_allergen_matches = list(matches)
    else:
        for r in page_obj.object_list:
            r.has_user_allergen = False
            r.user_allergen_matches = []

    no_results = not page_obj.object_list

    ctx = {
        "recipes": page_obj.object_list,
        "form": form,
        "page_obj": page_obj,
        "paginator": paginator,
        "from_profile": from_profile,
        "no_results": no_results,
        "selected_region": request.GET.get("region"),
    }
    return render(request, "mealapp/recipe_list.html", ctx)

from django.shortcuts import get_object_or_404, render, redirect
from django.urls import reverse
from django.contrib import messages

def recipe_detail(request, id):
    recipe = get_object_or_404(Recipe, id=id)

    liked = saved = False
    if request.user.is_authenticated:
        liked = RecipeLike.objects.filter(user=request.user, recipe=recipe).exists()
        saved = SavedRecipe.objects.filter(user=request.user, recipe=recipe).exists()

    like_count = RecipeLike.objects.filter(recipe=recipe).count()

    comments = Comment.objects.select_related("user").filter(recipe=recipe)

    
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect("login")  # or whatever your login url name is

        comment_form = CommentForm(request.POST)
        if comment_form.is_valid():
            new_comment = comment_form.save(commit=False)
            new_comment.user = request.user
            new_comment.recipe = recipe
            new_comment.save()
            return redirect(reverse("recipe_detail", kwargs={"id": recipe.id}) + "#comments")
        # If invalid, fall through and re-render with errors
    else:
        comment_form = CommentForm()

    try:
        similar = similar_recipes(recipe, k=8)
    except Exception:
        similar = []

    user_allergen_matches = []
    has_user_allergen = False
    if request.user.is_authenticated:
        try:
            profile = UserProfile.objects.get(user=request.user)
            user_allergen_ids = set(profile.allergens.values_list("id", flat=True))
            if user_allergen_ids:
                recipe_allergens = list(recipe.allergens.all())
                user_allergen_matches = [a for a in recipe_allergens if a.id in user_allergen_ids]
                has_user_allergen = bool(user_allergen_matches)
        except UserProfile.DoesNotExist:
            pass

    return render(
        request,
        "mealapp/recipe_detail.html",
        {
            "recipe": recipe,
            "liked": liked,
            "saved": saved,
            "like_count": like_count,
            "comments": comments,
            "comment_form": comment_form,
            "similar": similar,
            "user_allergen_matches": user_allergen_matches,
            "has_user_allergen": has_user_allergen,
        },
    )



# ---------------------------------------------------------------------
# Social actions: like / save / comment
# ---------------------------------------------------------------------

MAX_LIKES = 4
MAX_SAVED = 4

def toggle_like(request, id):
    """
    Like/unlike a recipe, but limit each user to MAX_LIKES.

    If it’s AJAX:
      - normal: like/unlike
      - if the limit is hit and not forced, return JSON so the UI can ask for confirmation
    """
    recipe = get_object_or_404(Recipe, id=id)
    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
    force = request.POST.get("force") == "true"

    if request.method != "POST":
        return redirect("recipe_detail", id=id)

    existing = RecipeLike.objects.filter(user=request.user, recipe=recipe).first()
    if existing and not force:
        existing.delete()
        if is_ajax:
            return JsonResponse({"status": "unliked"})
        messages.info(request, "Removed from your likes.")
        next_url = request.POST.get("next") or reverse("recipe_detail", args=[id])
        return redirect(next_url)

    current_likes = RecipeLike.objects.filter(user=request.user).order_by("created_at")
    like_count = current_likes.count()

    if like_count >= MAX_LIKES and not force:
        oldest = current_likes.first()
        if is_ajax and oldest:
            image_url = (oldest.recipe.image_url or oldest.recipe.image_src or "")
            return JsonResponse(
                {
                    "status": "limit",
                    "kind": "like",
                    "oldest_title": oldest.recipe.smart_title(),
                    "oldest_image": image_url,
                }
            )

        if oldest:
            oldest_title = oldest.recipe.smart_title()
            oldest.delete()
            messages.warning(
                request,
                f"Your oldest liked recipe ({oldest_title}) was removed to make space.",
            )

    if like_count >= MAX_LIKES and force:
        oldest = current_likes.first()
        if oldest:
            oldest.delete()

    RecipeLike.objects.get_or_create(user=request.user, recipe=recipe)

    if is_ajax:
        return JsonResponse({"status": "liked"})

    messages.success(request, "Saved to your likes.")
    next_url = request.POST.get("next") or reverse("recipe_detail", args=[id])
    return redirect(next_url)

@login_required
def toggle_save(request, id):
    """
    Save/unsave a recipe (bookmark), capped at MAX_SAVED.
    Same idea as toggle_like, including AJAX flow + confirmation when the cap is hit.
    """
    recipe = get_object_or_404(Recipe, id=id)
    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
    force = request.POST.get("force") == "true"

    if request.method != "POST":
        return redirect("recipe_detail", id=id)

    existing = SavedRecipe.objects.filter(user=request.user, recipe=recipe).first()
    if existing and not force:
        existing.delete()
        if is_ajax:
            return JsonResponse({"status": "unsaved"})
        messages.info(request, "Removed from your saved recipes.")
        next_url = request.POST.get("next") or reverse("recipe_detail", args=[id])
        return redirect(next_url)

    current_saved = SavedRecipe.objects.filter(user=request.user).order_by(
        "created_at"
    )
    saved_count = current_saved.count()

    if saved_count >= MAX_SAVED and not force:
        oldest = current_saved.first()
        if is_ajax:
            image_url = (
                oldest.recipe.image_url
                or oldest.recipe.image_src
                or ""
            )
            return JsonResponse(
                {
                    "status": "limit",
                    "kind": "save",
                    "oldest_title": oldest.recipe.smart_title(),
                    "oldest_image": image_url,
                }
            )

        oldest_title = oldest.recipe.smart_title()
        oldest.delete()
        messages.warning(
            request,
            f"Your oldest saved recipe ({oldest_title}) was removed to make space.",
        )

    if saved_count >= MAX_SAVED and force:
        oldest = current_saved.first()
        if oldest:
            oldest.delete()

    SavedRecipe.objects.get_or_create(user=request.user, recipe=recipe)

    if is_ajax:
        return JsonResponse({"status": "saved"})

    messages.success(request, "Saved to your recipes.")
    next_url = request.POST.get("next") or reverse("recipe_detail", args=[id])
    return redirect(next_url)


@login_required
def add_comment(request, id):
    """Posts a comment (and rating if provided) for a recipe."""
    recipe = get_object_or_404(Recipe, id=id)
    if request.method == "POST":
        form = CommentForm(request.POST)
        if form.is_valid():
            c = form.save(commit=False)
            c.user = request.user
            c.recipe = recipe
            c.save()
            messages.success(request, "Comment posted.")
        else:
            messages.error(request, "Please fix the errors in your comment.")
    return redirect("recipe_detail", id=id)


# ---------------------------------------------------------------------
# Profile dashboard ("My Profile")
# ---------------------------------------------------------------------


@login_required
def me(request):
    """
    Profile/dashboard page:
      - lets users save preferences
      - builds the "Filter meals for me" link from saved profile data
      - shows recommendations (only if user has liked something)
      - shows liked + saved recipes (and avoids allergens)
    """
    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    # Quick check: do we have *any* preferences filled in?
    has_prefs = bool(
        (profile.goal or "").strip()
        or profile.diet_types.exists()
        or profile.allergens.exists()
        or (profile.region_preference or "").strip()
        or profile.diabetic_friendly
        or profile.hypertensive_friendly
    )

    # If they haven’t filled anything yet, open edit mode automatically
    editing = False
    if request.method == "GET":
        if not has_prefs:
            editing = True
        elif request.GET.get("edit") == "1":
            editing = True

    def build_filter_url(profile_obj: UserProfile) -> str:
        """
        Creates the /recipes/ URL with query params based on saved preferences.
        This makes it easy for users to tweak filters after landing on the page.
        """
        params = {
            "from_profile": "1",
        }

        # If goal is "none", don’t bother sending it
        goal_value = (profile_obj.goal or "").strip()
        if goal_value and goal_value != "none":
            params["goal"] = goal_value

        # Convert stored DietType names into slugs used by the filtering logic
        diet_slugs = []
        for name in profile_obj.diet_types.values_list("name", flat=True):
            key = (name or "").strip().lower()
            key_norm = key.replace("-", " ").strip()

            if key_norm in ("keto", "low carb"):
                diet_slugs.append("keto")
            elif key_norm == "balanced":
                diet_slugs.append("balanced")
            elif key_norm in ("dairy free", "dairy-free"):
                diet_slugs.append("dairy_free")
            elif key_norm in ("gluten free", "gluten-free"):
                diet_slugs.append("gluten_free")
            elif key_norm == "vegan":
                diet_slugs.append("vegan")
            elif key_norm == "vegetarian":
                diet_slugs.append("vegetarian")
            elif key_norm == "pescatarian":
                diet_slugs.append("pescatarian")

        if diet_slugs:
            params["diet_type"] = sorted(set(diet_slugs))

        # Allergens get excluded by ID
        allergen_ids = list(profile_obj.allergens.values_list("id", flat=True))
        if allergen_ids:
            params["exclude_allergens"] = [str(i) for i in allergen_ids]

        # Region preference
        if (profile_obj.region_preference or "").strip():
            params["region"] = profile_obj.region_preference

        # Health flags
        if profile_obj.diabetic_friendly:
            params["diabetic_friendly"] = "1"
        if profile_obj.hypertensive_friendly:
            params["hypertensive_friendly"] = "1"

        base_url = reverse("recipe_list")
        query = urlencode(params, doseq=True)
        return f"{base_url}?{query}" if query else base_url

    # POST = user is saving preferences
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=profile)
        action = request.POST.get("action") or "save_only"

        if form.is_valid():
            profile = form.save()
            has_prefs = True

            if action == "filter":
                messages.success(
                    request,
                    "Preferences saved. Showing meals for you.",
                )
                return redirect(build_filter_url(profile))

            messages.success(request, "Preferences updated.")
            return redirect("me")

        messages.error(request, "Please correct the errors below.")
        editing = True
    else:
        form = ProfileForm(instance=profile)

    # ---- Recommendations (only works properly once the user has liked something) ----
    liked_count = RecipeLike.objects.filter(user=request.user).count()
    if liked_count:
        try:
            recs = user_recommendations(request.user, k=3)
        except Exception:
            recs = []
    else:
        recs = []

    # ---- Apply profile preferences to recommendations too ----
    if recs and profile:
        base_ids = [r.id for r in recs]
        rec_qs = Recipe.objects.filter(id__in=base_ids)

        # Goal-based rules (same general logic as recipe_list)
        goal = (profile.goal or "").strip()
        if goal == "low_carb":
            rec_qs = rec_qs.filter(carbs_g__isnull=False, carbs_g__lte=30)
        elif goal == "high_protein":
            rec_qs = rec_qs.filter(protein_g__isnull=False, protein_g__gte=25)
        elif goal == "weight_loss":
            rec_qs = rec_qs.filter(calories__isnull=False, calories__lte=500)
        elif goal == "weight_gain":
            rec_qs = rec_qs.filter(calories__isnull=False, calories__gte=600)
        elif goal == "balanced":
            rec_qs = rec_qs.filter(
                calories__isnull=False,
                calories__gte=400,
                calories__lte=700,
            )

        # Region preference filtering
        region = (profile.region_preference or "").strip()
        if region:
            region_keyword_map = {
                "africa": "afric",
                "europe": "europe",
                "asia": "asia",
                "americas": "america",
                "middle_east": "middle",
            }
            keyword = region_keyword_map.get(region, region)

            rec_qs = rec_qs.filter(
                Q(cuisine__region__iexact=region)
                | Q(cuisine__name__icontains=keyword)
            )

        # Diet types: map DietType.name → internal slugs used for filtering
        diet_slugs = set()
        for name in profile.diet_types.values_list("name", flat=True):
            key = (name or "").strip().lower()
            key_norm = key.replace("-", " ").strip()

            if key_norm in ("keto", "low carb"):
                diet_slugs.add("keto")
            elif key_norm == "balanced":
                diet_slugs.add("balanced")
            elif key_norm in ("dairy free", "dairy-free"):
                diet_slugs.add("dairy_free")
            elif key_norm in ("gluten free", "gluten-free"):
                diet_slugs.add("gluten_free")
            elif key_norm == "vegan":
                diet_slugs.add("vegan")
            elif key_norm == "vegetarian":
                diet_slugs.add("vegetarian")
            elif key_norm == "pescatarian":
                diet_slugs.add("pescatarian")

        if "keto" in diet_slugs:
            rec_qs = rec_qs.filter(
                carbs_g__isnull=False,
                carbs_g__lte=20,
            )

        if "vegan" in diet_slugs:
            for word in MEAT_WORDS + FISH_WORDS + DAIRY_EGG_WORDS:
                rec_qs = rec_qs.exclude(ingredients_text__icontains=word)

        if "vegetarian" in diet_slugs:
            for word in MEAT_WORDS + FISH_WORDS:
                rec_qs = rec_qs.exclude(ingredients_text__icontains=word)

        if "pescatarian" in diet_slugs:
            for word in MEAT_WORDS:
                rec_qs = rec_qs.exclude(ingredients_text__icontains=word)
            fish_q = Q()
            for word in FISH_WORDS:
                fish_q |= Q(ingredients_text__icontains=word)
            rec_qs = rec_qs.filter(fish_q)

        if "dairy_free" in diet_slugs:
            for word in DAIRY_EGG_WORDS:
                rec_qs = rec_qs.exclude(ingredients_text__icontains=word)

        if "gluten_free" in diet_slugs:
            for word in ["wheat", "barley", "rye", "pasta", "breadcrumbs", "flour"]:
                rec_qs = rec_qs.exclude(ingredients_text__icontains=word)

        # Health flags
        if profile.diabetic_friendly:
            rec_qs = rec_qs.filter(
                carbs_g__isnull=False,
                carbs_g__lte=40,
            )

        if profile.hypertensive_friendly:
            rec_qs = rec_qs.filter(
                sodium_mg__isnull=False,
                sodium_mg__lte=600,
            )

        # Keep recommender ranking but drop anything that failed the extra filtering
        allowed_ids = set(rec_qs.values_list("id", flat=True))
        recs = [r for r in recs if r.id in allowed_ids]

    # ---- Liked & saved (show top 4) ----
    liked_recipes = (
        Recipe.objects.filter(likes__user=request.user)
        .select_related("cuisine")
        .annotate(num_likes=Count("likes"))
        .order_by("-num_likes", "-id")[:4]
    )

    saved_recipes = (
        Recipe.objects.filter(saved_by__user=request.user)
        .select_related("cuisine")
        .order_by("-saved_by__created_at")[:4]
    )

    # ---- Allergen handling: mark + remove unsafe recipes ----
    user_allergen_ids = set(profile.allergens.values_list("id", flat=True))

    def mark_has_user_allergen(recipes):
        """
        Adds a has_user_allergen attribute so templates can show warnings.
        If anything goes wrong, default to False (don’t crash the page).
        """
        if not user_allergen_ids:
            for r in recipes:
                setattr(r, "has_user_allergen", False)
            return

        for r in recipes:
            try:
                setattr(
                    r,
                    "has_user_allergen",
                    r.allergens.filter(id__in=user_allergen_ids).exists(),
                )
            except Exception:
                setattr(r, "has_user_allergen", False)

    # Recommendations: mark + filter out allergen matches
    if recs:
        mark_has_user_allergen(recs)
        recs = [r for r in recs if not getattr(r, "has_user_allergen", False)]

    # Liked/saved: mark + filter out allergen matches
    mark_has_user_allergen(liked_recipes)
    mark_has_user_allergen(saved_recipes)

    if user_allergen_ids:
        liked_recipes = [
            r for r in liked_recipes if not getattr(r, "has_user_allergen", False)
        ]
        saved_recipes = [
            r for r in saved_recipes if not getattr(r, "has_user_allergen", False)
        ]

    context = {
        "profile": profile,
        "form": form,
        "editing": editing,
        "has_prefs": has_prefs,
        "filter_url": build_filter_url(profile),
        "liked_recipes": liked_recipes,
        "saved_recipes": saved_recipes,
        "recs": recs,
        "has_likes_for_recs": bool(liked_count),
        "current_meal_plan": None,
        "has_current_plan": False,
    }
    return render(request, "mealapp/profile.html", context)


# ---------------------------------------------------------------------
# Profile alias + SAFE placeholders for meal planning (demo-only)
# ---------------------------------------------------------------------


@login_required
def profile(request):
    """
    Small alias to the dashboard view (me).
    This makes templates happy with either {% url 'profile' %} or {% url 'me' %}.
    """
    return me(request)


@login_required
def plan_preview(request):
    """
    TEMP: weekly meal planning is disabled for  version.
    """
    messages.info(
        request,
        "Weekly meal planning is temporarily disabled for this demo.",
    )
    return redirect("profile")


@login_required
def plan_apply(request):
    """
    TEMP: placeholder so /plan/apply/ doesn’t 404.
    """
    messages.info(
        request,
        "Meal plan changes are not enabled in this version.",
    )
    return redirect("profile")


@login_required
def plan_view_current(request):
    """
    GET: show the saved plan for "this" week (default) or "next" week (?week=next).
    POST: generate or regenerate that week's plan.
    Next week's plan can be created from Friday onwards.
    """
    today = date.today()
    this_monday = today - timedelta(days=today.weekday())
    can_plan_next = today.weekday() >= 4  # Fri, Sat, Sun

    week = request.POST.get("week") or request.GET.get("week") or "this"
    if week != "next":
        week = "this"
    monday = this_monday + timedelta(days=7) if week == "next" else this_monday

    has_next_plan = MealPlan.objects.filter(
        user=request.user, start_date=this_monday + timedelta(days=7)
    ).exists()

    # Next week is only available from Friday, or if it already exists
    if week == "next" and not (can_plan_next or has_next_plan):
        messages.info(request, "You can plan next week from Friday.")
        return redirect("weekly_plan")

    if request.method == "POST":
        generate_and_save_weekly_plan(request.user, start_date=monday)
        messages.success(request, "Your plan has been generated.")
        url = reverse("weekly_plan")
        return redirect(f"{url}?week=next" if week == "next" else url)

    meal_plan = MealPlan.objects.filter(user=request.user, start_date=monday).first()
    plan = []
    if meal_plan:
        items = meal_plan.items.select_related("recipe", "recipe__cuisine")
        by_slot = {(i.date, i.meal_type): i.recipe for i in items}
        for offset in range(7):
            d = monday + timedelta(days=offset)
            plan.append(
                {
                    "date": d,
                    "meals": [
                        {"meal_type": mt, "recipe": by_slot.get((d, mt))}
                        for mt in ("breakfast", "lunch", "dinner", "snack")
                    ],
                }
            )

    return render(
        request,
        "mealapp/meal_plan.html",
        {
            "plan": plan,
            "week": week,
            "monday": monday,
            "can_plan_next": can_plan_next,
            "has_next_plan": has_next_plan,
        },
    )

@login_required
def plan_generate_current(request):
    """
    TEMP: placeholder so {% url 'plan_generate_current' %} doesn’t break templates.
    """
    messages.info(request, "Meal plan generation is not available right now.")
    return redirect("profile")


@login_required
def plan_generate_next_week(request):
    """
    TEMP: placeholder for “generate next week” so templates don’t error.
    """
    messages.info(
        request,
        "Next week's meal plan cannot be generated in this version.",
    )
    return redirect("profile")
