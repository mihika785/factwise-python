"""
Minimal Django settings.

The app persists data in JSON files under db/ (see storage.py), so no Django
database, ORM, sessions or auth apps are configured.
"""
import os

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-secret-key-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]

ROOT_URLCONF = "planner.urls"
INSTALLED_APPS = []
MIDDLEWARE = []
DATABASES = {}

USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
