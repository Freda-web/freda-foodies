# config/urls.py
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views

from mealapp.views import EmailOrUsernameLoginView, logout_view

urlpatterns = [
    path("admin/", admin.site.urls),

    # All main app URLs (landing, recipes, profile, plan, etc.)
    path("", include("mealapp.urls")),

    # Auth
    path("login/", EmailOrUsernameLoginView.as_view(), name="login"),
    path("logout/", logout_view, name="logout"),
]

# Password reset flow
urlpatterns += [
    path(
        "password_reset/",
        auth_views.PasswordResetView.as_view(
            template_name="mealapp/password_reset.html",
            email_template_name="mealapp/password_reset_email.txt",
            html_email_template_name="mealapp/password_reset_email.html",
            subject_template_name="mealapp/password_reset_subject.txt",
        ),
        name="password_reset",
    ),
    path(
        "password_reset_done/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="mealapp/password_reset_done.html"
        ),
        name="password_reset_done",
    ),
    path(
        "reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="mealapp/password_reset_confirm.html"
        ),
        name="password_reset_confirm",
    ),
    path(
        "reset/done/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="mealapp/password_reset_complete.html"
        ),
        name="password_reset_complete",
    ),
]

# if settings.DEBUG:
#     urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
#     urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
