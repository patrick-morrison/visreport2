from django.contrib import admin

from .models import Conditions, Switch


@admin.register(Conditions)
class ConditionsAdmin(admin.ModelAdmin):
    list_display = ('date', 'source', 'wind', 'swell', 'updated')
    list_filter = ('source',)
    date_hierarchy = 'date'


@admin.register(Switch)
class SwitchAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'show_outlook')
    list_editable = ('show_outlook',)
    list_display_links = None

    def has_add_permission(self, request):
        return not Switch.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
