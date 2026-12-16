# mealapp/management/commands/seed_likes.py
import random
from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth import get_user_model
from django.db import transaction

from mealapp.models import Recipe, RecipeLike, Comment


REVIEW_TEXTS = [
    "So flavourful and surprisingly simple to make!",
    "This has become a weekly staple in my house.",
    "Loved how light but filling this was.",
    "Perfect balance of healthy and comforting.",
    "The spices were spot on – saving this one.",
    "Really easy to follow and turned out great.",
    "Healthy but still feels like a treat.",
]


class Command(BaseCommand):
    """
    Seeds some random likes (and optional demo comments) so the UI + recommender
    have something to work with.

    You can use it in a few ways:

      - Seed likes for one existing user:
        python manage.py seed_likes --username freda --likes 30

      - Seed likes for every existing user:
        python manage.py seed_likes --all-users --likes 10

      - Create demo users and seed likes for them:
        python manage.py seed_likes --fake-users 5 --likes 15 --prefix demo
    """
    help = "Seed random recipe likes (and demo comments) so recommender + UI have data."

    def add_arguments(self, parser):
        parser.add_argument("--username", help="Seed likes for one specific username.")
        parser.add_argument(
            "--all-users",
            action="store_true",
            dest="all_users",
            help="Seed likes for all existing users.",
        )
        parser.add_argument(
            "--fake-users",
            type=int,
            default=0,
            dest="fake_users",
            help="Create N demo users and seed likes for them.",
        )
        parser.add_argument(
            "--likes",
            type=int,
            default=20,
            help="How many likes to add per user (default: 20).",
        )
        parser.add_argument(
            "--prefix",
            default="user",
            help="Prefix for demo usernames (default: 'user').",
        )
        parser.add_argument(
            "--max-recipes",
            type=int,
            default=0,
            help="Limit how many recipes are used as the pool (0 = use all).",
        )

    @transaction.atomic
    def handle(self, *args, **opts):
        User = get_user_model()
        likes_per_user = max(0, opts["likes"])
        max_recipes = max(0, opts["max_recipes"])

        # Build the recipe pool we’re picking from
        recipe_qs = Recipe.objects.all()
        if max_recipes > 0:
            recipe_ids = list(recipe_qs.values_list("id", flat=True)[:max_recipes])
        else:
            recipe_ids = list(recipe_qs.values_list("id", flat=True))

        if not recipe_ids:
            raise CommandError("No recipes found yet — seed/import recipes first.")

        # Figure out which users we’re seeding for
        targets = []

        if opts["username"]:
            try:
                targets.append(User.objects.get(username=opts["username"]))
            except User.DoesNotExist:
                raise CommandError(f"User '{opts['username']}' not found.")

        if opts["all_users"]:
            targets.extend(list(User.objects.all()))

        # Create demo users if requested
        fake_n = int(opts["fake_users"])
        prefix = opts["prefix"].strip() or "user"
        for i in range(fake_n):
            uname = f"{prefix}{i+1}"
            if not User.objects.filter(username=uname).exists():
                u = User.objects.create_user(
                    username=uname,
                    email=f"{uname}@example.com",
                    password="DemoPass123!",
                )
                targets.append(u)

        # De-dupe targets
        uniq = []
        seen = set()
        for u in targets:
            if u.id not in seen:
                uniq.append(u)
                seen.add(u.id)
        targets = uniq

        if not targets:
            raise CommandError(
                "No target users picked. Use --username, --all-users, or --fake-users."
            )

        created_likes = 0
        created_comments = 0

        for u in targets:
            pool = recipe_ids[:]
            random.shuffle(pool)
            pick = pool[:likes_per_user]

            for rid in pick:
                like, like_created = RecipeLike.objects.get_or_create(
                    user=u,
                    recipe_id=rid,
                )
                if like_created:
                    created_likes += 1

                
                recipe = Recipe.objects.get(id=rid)
                if not Comment.objects.filter(user=u, recipe=recipe).exists():
                    Comment.objects.create(
                        user=u,
                        recipe=recipe,
                        text=random.choice(REVIEW_TEXTS),
                        rating=random.randint(4, 5),  
                    )
                    created_comments += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded likes: {created_likes} and comments: {created_comments} "
                f"across {len(targets)} user(s)."
            )
        )
