# mealapp/auth_backends.py
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model
from django.db.models import Q

User = get_user_model()

class EmailOrUsernameBackend(ModelBackend):
    """
    Custom auth backend so users can log in with either:
    - their username, or
    - their email address

    Still uses Django's normal password check + user_can_authenticate().
    """
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            # If Django didn't pass "username", grab whatever field is used as the login identifier
            username = kwargs.get(User.USERNAME_FIELD)

        if not username or not password:
            return None

        # Try matching either username exactly or email (case-insensitive)
        qs = User.objects.filter(
            Q(**{User.USERNAME_FIELD: username}) | Q(email__iexact=username)
        )
        user = qs.first()
        if not user:
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
