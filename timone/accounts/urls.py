"""Solo le viste di allauth che servono: niente registrazione, recupero o cambio password (D-05).

I nomi `account_*` e `openid_connect_*` sono quelli che allauth cerca con `reverse`.
"""

from allauth.account import views as allauth_views
from allauth.socialaccount.providers.openid_connect import views as oidc
from django.urls import include, path

from . import views

urlpatterns = [
    path("accounts/login/", views.accesso, name="account_login"),
    path("accounts/logout/", allauth_views.logout, name="account_logout"),
    path("accounts/inactive/", allauth_views.account_inactive, name="account_inactive"),
    path("accounts/reauthenticate/", allauth_views.reauthenticate, name="account_reauthenticate"),
    path("accounts/2fa/", include("allauth.mfa.urls")),
    path("accounts/oidc/<str:provider_id>/login/", oidc.login, name="openid_connect_login"),
    path(
        "accounts/oidc/<str:provider_id>/login/callback/",
        oidc.callback,
        name="openid_connect_callback",
    ),
    path("accounts/annullato/", views.accesso_annullato, name="socialaccount_login_cancelled"),
    path("accesso-emergenza/", views.accesso_emergenza, name="accesso_emergenza"),
    path("", include("timone.accounts.urls_gestione")),
]
