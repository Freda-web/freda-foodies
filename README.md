# Freda's Foodies – Personalised Intercontinental Meal Planning System

A Django web application that helps people discover recipes from around the world that fit their dietary needs, and plan their week of meals. Built as an individual project.

## What it does

- **Accounts:** registration, login and password reset.
- **Dietary profile:** users save their diet types, allergens, preferred region and goals, and recipe results respect them.
- **Recipe discovery:** browse, search and filter recipes by cuisine and ingredients (for example `?q=chicken, rice`).
- **Recipe pages:** like, save and comment on recipes.
- **Recommended for you:** a hybrid recommender (see below) suggests recipes based on what a user and similar users have liked.
- **Weekly meal plan:** generate a 7-day plan (breakfast, lunch, dinner, snack) from your saved preferences and allergens, regenerate it with a confirmation step, and plan next week from Friday.
- **Allergen and health tagging:** management commands tag recipes with the UK 14 allergens and as diabetic- or hypertensive-friendly.

## How the recommender works

`mealapp/services/recommender.py` combines two signals:

1. **Collaborative filtering (70% by default):** finds users with similar likes using Jaccard similarity, then scores recipes those users liked.
2. **Content-based filtering (30% by default):** builds a TF-IDF profile from the text of the recipes the user liked (title, ingredients, tags, summary) and scores other recipes by cosine similarity. Recipes with no similarity to anything the user liked are not recommended.

Both score sets are min-max normalised, merged, filtered by the user's saved profile, and the top `k` are returned. When there is not enough signal the function returns an empty list instead of random recipes.

An offline evaluation command is included: `python manage.py evaluate_recommender`.

## Tech stack

Python 3.12 · Django 5 · PostgreSQL · scikit-learn, NumPy, pandas · Bootstrap 5 · Spoonacular API (recipe data) · pytest and pytest-django · Locust (load testing)

## Getting started

You need Python 3.12 and a local PostgreSQL server.

```bash
git clone https://github.com/Freda-web/freda-foodies.git
cd freda-foodies
python -m venv venv
source venv/Scripts/activate        # Windows (Git Bash); use venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env                # then fill in your own values
```

Create a PostgreSQL database and user matching the `DATABASES` section of `config/settings.py` (database `mealplanner`, user `mealuser`, host `127.0.0.1`, port `5432`), then:

```bash
python manage.py migrate
python manage.py seed_allergens
python manage.py runserver
```

Open http://127.0.0.1:8000. Set `DEBUG=True` in `.env` for local development, otherwise Django will not serve the CSS file.

### Loading recipes

Recipes are imported from the Spoonacular API, so the repository contains no recipe data. Add your own `SPOONACULAR_API_KEY` to `.env`, then for example:

```bash
python manage.py import_spoonacular_recipes --cuisine="Italian" --number=20
python manage.py infer_allergens
python manage.py auto_tag_health
```

`generate_synthetic_likes` and `seed_likes` create demo likes so the recommender has data to work with.

## Running the tests

```bash
python -m pytest
```

34 automated tests cover registration and login, profile forms, recipe models, profile-based recipe filtering, view access rules, and the recommender.

## Project structure

```
config/               Django settings, URLs, WSGI/ASGI
mealapp/
  models.py           Recipe, Cuisine, Allergen, UserProfile, likes, comments, meal plans
  views.py, forms.py  Pages and forms
  services/           recommender, meal-plan builder, Spoonacular client, evaluation
  management/commands Data import, tagging, seeding and evaluation commands
  templates/, static/ Front end
  tests/              pytest test suite
locustfile.py         Load-test scenarios
```

## Testing and quality

Besides the unit and integration tests, the project was load tested with Locust (30 simulated concurrent users, no failed requests), its APIs were checked with Postman, and its pages were assessed for accessibility with WAVE.

## Author

Irese Freda Bazuaye – [LinkedIn](https://www.linkedin.com/in/irese-bazuaye-10077934b/)
