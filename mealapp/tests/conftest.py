# conftest.py
# Pytest setup so Django knows which settings to use when running tests

import os
import django

# Point Django to the project settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Initialise Django before any tests run
django.setup()
