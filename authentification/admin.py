from django.contrib import admin

from .models import DeuxFacteurs


@admin.register(DeuxFacteurs)
class DeuxFacteursAdmin(admin.ModelAdmin):
    """Seulement voir qui l'a activée, et la retirer (téléphone perdu d'un autre administrateur).
    Le secret et les codes de secours ne sont jamais affichés."""
    list_display = ('utilisateur', 'active_le', 'codes_restants')
    fields = ('utilisateur', 'active_le')
    readonly_fields = fields

    @admin.display(description='codes de secours restants')
    def codes_restants(self, obj):
        return len(obj.codes_secours)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
