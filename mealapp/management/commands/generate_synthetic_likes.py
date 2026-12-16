# mealapp/management/commands/generate_synthetic_likes.py

import random
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.db import transaction

from mealapp.models import Recipe, RecipeLike, Comment


class Command(BaseCommand):
    """
    Seeds synthetic activity so the app looks busy:
    - creates a set of realistic demo users
    - generates likes + (sometimes) comments across recipes

    This is mainly for the recommender.
    """

    help = "Generate synthetic likes/comments from realistic demo users."

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()

        # 1) Clean up ONLY old demo users (safe to re-run without clutter)
        old_qs = User.objects.filter(username__startswith="demo_")
        old_count = old_qs.count()
        old_qs.delete()
        self.stdout.write(self.style.WARNING(f"Deleted {old_count} old demo_ users."))

        # 2) Diverse demo users (names are just placeholders for realistic variety)
        demo_users_data = [
            ("nina_patel",     "Nina",     "Patel"),      # South Asia / UK
            ("kwame_addo",     "Kwame",    "Addo"),       # West Africa
            ("sofia_rossi",    "Sofia",    "Rossi"),      # Southern Europe
            ("li_wei",         "Li",       "Wei"),        # East Asia
            ("fatima_hassan",  "Fatima",   "Hassan"),     # MENA
            ("miguel_santos",  "Miguel",   "Santos"),     # Latin America / Iberia
            ("ayesha_khan",    "Ayesha",   "Khan"),       # South Asia
            ("james_oconnor",  "James",    "Oconnor"),    # UK / Ireland
            ("amelia_brown",   "Amelia",   "Brown"),      # UK
            ("tariq_ali",      "Tariq",    "Ali"),        # South Asia / MENA
            ("linda_mbeki",    "Linda",    "Mbeki"),      # Southern Africa
            ("yara_silva",     "Yara",     "Silva"),      # Brazil / Portugal
            ("hassan_omar",    "Hassan",   "Omar"),       # MENA / East Africa
            ("chen_mei",       "Chen",     "Mei"),        # East Asia
            ("elena_popov",    "Elena",    "Popov"),      # Eastern Europe
            ("daniel_mensah",  "Daniel",   "Mensah"),     # West Africa
        ]

        users = []
        for username, first, last in demo_users_data:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={
                    "email": f"{username}@example.com",
                    "first_name": first,
                    "last_name": last,
                },
            )
            if created:
                # Same password for demo 
                user.set_password("DemoPass123!")
                user.save()
            users.append(user)

        self.stdout.write(self.style.SUCCESS(f"Created/updated {len(users)} demo users."))

        # 3) Pull recipes (we need something to like/comment on)
        recipes = list(Recipe.objects.all())
        if not recipes:
            self.stdout.write(self.style.ERROR("No recipes found. Seed recipes first."))
            return

        # 4) Comment text pool (reused across recipes, avoids duplicates per recipe)
        comments_pool = [
            "The spices were spot on – saving this one.",
            "Really easy to follow and turned out great.",
            "Perfect for busy weeknights.",
            "Loved the flavours, will definitely make again.",
            "Nice balance of healthy and comforting.",
            "Portions were generous and very filling.",
            "Tasted restaurant-quality but simple to cook.",
            "My family asked for seconds straight away.",
            "Great way to use up veggies I had at home.",
            "Will add this to my regular meal rotation.",
            "Light but still satisfying – ideal for lunch.",
            "The texture came out better than expected.",
            "Loved how fresh it tasted.",
            "The instructions were very clear and simple.",
            "Great option when I want something healthy but quick.",
            "Flavours were well balanced, not too salty.",
            "Worked really well for meal prep.",
            "Kids actually enjoyed this one!",
            "Nice mix of veggies and protein.",
            "Will definitely cook this for friends.",
        ]

        total_likes = 0
        total_comments = 0

        # 5) For each recipe: pick a chunk of users to interact with it
        for recipe in recipes:
            # Random number of users per recipe (keeps it feeling “natural”)
            n_users = random.randint(5, min(len(users), 12))
            selected_users = random.sample(users, n_users)

            # Copy + shuffle so each recipe gets a different set/order
            per_recipe_comments = comments_pool[:]
            random.shuffle(per_recipe_comments)

            for user in selected_users:
                # Like (get_or_create so re-running doesn’t spam duplicates)
                _, like_created = RecipeLike.objects.get_or_create(
                    user=user,
                    recipe=recipe,
                )
                if like_created:
                    total_likes += 1

                # About 70% chance: also leave a comment 
                if random.random() < 0.7 and per_recipe_comments:
                    text = per_recipe_comments.pop()
                    rating = random.randint(4, 5)

                    _, comment_created = Comment.objects.get_or_create(
                        user=user,
                        recipe=recipe,
                        defaults={
                            "text": text,
                            "rating": rating,
                        },
                    )
                    if comment_created:
                        total_comments += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {total_likes} new likes and {total_comments} new comments "
                f"across {len(users)} demo users and {len(recipes)} recipes."
            )
        )
