# mealapp/auth_backends.py

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model
from django.db.models import Q

# Use the project's active User model (supports custom user models too)
UserModel = get_user_model()


class EmailOrUsernameBackend(ModelBackend):
    """
    Custom authentication backend that allows users to log in with:
      - username OR
      - email address
    using a case-insensitive match.

    Notes:
    - Permissions, groups, and "has_perm" behaviour still come from ModelBackend.
    - This backend only changes how the user object is looked up during login.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        # Defensive guard:
        # Django may call authenticate() with missing credentials depending on flow.
        if username is None or password is None:
            return None

        # "username" here is whatever the login form submits.
        # We treat it as either a username or an email value.
        login_value = (username or "").strip()

        # Look up the first user whose username OR email matches (case-insensitive).
        # Using .first() avoids raising DoesNotExist, and keeps behaviour predictable.
        try:
            user = (
                UserModel.objects
                .filter(Q(username__iexact=login_value) | Q(email__iexact=login_value))
                .first()
            )
        except Exception:
            # If the database/query fails for any reason, fail authentication safely.
            return None

        # No matching user found -> authentication fails
        if not user:
            return None

        # Password check + standard "can authenticate" check (e.g., active user)
        if user.check_password(password) and self.user_can_authenticate(user):
            return user

        # Anything else -> invalid credentials
        return None
