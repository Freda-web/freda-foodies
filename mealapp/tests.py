from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model

from .models import Recipe, Cuisine, RecipeLike, SavedRecipe, Comment

User = get_user_model()


class SmokeAndSecurityTests(TestCase):
    """
    Basic smoke and security tests.
    These are mainly here to confirm that core pages and actions
    load correctly and don’t break under n use.
    """

    def setUp(self):
        # Create a test user we can log in with
        self.user = User.objects.create_user(
            username="freda",
            email="freda@test.com",
            password="Pass12345!!",
        )

        # Minimal recipe setup for like/save/comment tests
        self.cuisine = Cuisine.objects.create(name="International", region="")
        self.recipe = Recipe.objects.create(
            title="Test Soup",
            cuisine=self.cuisine,
            ingredients_text="water, salt",
        )

    def test_home_page_loads(self):
        """Home page should load successfully for any user."""
        resp = self.client.get(reverse("index"))
        self.assertEqual(resp.status_code, 200)

    def test_recipe_str(self):
        """__str__ should return something readable (usually the title)."""
        self.assertIn("Test Soup", str(self.recipe))

    def test_like_creates_row_in_database(self):
        """
        Liking a recipe should create a RecipeLike entry for the user.
        """
        self.client.login(username="freda", password="Pass12345!!")
        url = reverse("toggle_like", kwargs={"id": self.recipe.id})
        resp = self.client.post(url, follow=True)

        self.assertIn(resp.status_code, (200, 302))
        self.assertTrue(
            RecipeLike.objects.filter(user=self.user, recipe=self.recipe).exists()
        )

    def test_save_creates_row_in_database(self):
        """
        Saving a recipe should create a SavedRecipe entry for the user.
        """
        self.client.login(username="freda", password="Pass12345!!")
        url = reverse("toggle_save", kwargs={"id": self.recipe.id})
        resp = self.client.post(url, follow=True)

        self.assertIn(resp.status_code, (200, 302))
        self.assertTrue(
            SavedRecipe.objects.filter(user=self.user, recipe=self.recipe).exists()
        )

    def test_logged_in_user_can_post_comment(self):
        """
        Logged-in users should be able to post a comment and rating
        on a recipe detail page.
        """
        self.client.login(username="freda", password="Pass12345!!")
        url = reverse("recipe_detail", kwargs={"id": self.recipe.id})

        resp = self.client.post(
            url,
            data={"text": "Nice recipe!", "rating": 5},
            follow=True,
        )

        self.assertIn(resp.status_code, (200, 302))
        self.assertTrue(
            Comment.objects.filter(
                user=self.user,
                recipe=self.recipe,
                text="Nice recipe!",
                rating=5,
            ).exists()
        )
