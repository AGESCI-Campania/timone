from django.contrib import admin

from .models import User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    """Consultazione: gli account nascono da installa.sh e, con il modulo accessi, da Sestante."""

    list_display = ("email", "first_name", "last_name", "is_active", "last_login")
    search_fields = ("email", "first_name", "last_name")
    fields = ("email", "first_name", "last_name", "is_active", "last_login", "date_joined")
    readonly_fields = ("email", "last_login", "date_joined")

    def get_readonly_fields(self, request, obj=None):
        # Il superutente di emergenza non si può disattivare per sbaglio: resterebbero tutti fuori
        extra = ("is_active",) if obj is not None and obj.is_superuser else ()
        return (*self.readonly_fields, *extra)

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    def has_add_permission(self, request) -> bool:
        return False
