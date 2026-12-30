"""Solo le viste di allauth che servono: niente registrazione, recupero o cambio password (D-05).

I nomi `account_*` sono quelli che allauth cerca con `reverse`.
"""

from allauth.account import views as allauth_views
from django.urls import include, path

from . import views

urlpatterns = [
    path("accounts/login/", views.accesso, name="account_login"),
    path("accounts/logout/", allauth_views.logout, name="account_logout"),
    path("accounts/inactive/", allauth_views.account_inactive, name="account_inactive"),
    path("accounts/reauthenticate/", allauth_views.reauthenticate, name="account_reauthenticate"),
    path("accounts/2fa/", include("allauth.mfa.urls")),
    path("accesso-emergenza/", views.accesso_emergenza, name="accesso_emergenza"),
]
