from django.contrib import admin

from .models import Conditions


@admin.register(Conditions)
class ConditionsAdmin(admin.ModelAdmin):
    list_display = ('date', 'source', 'wind', 'swell', 'updated')
    list_filter = ('source',)
    date_hierarchy = 'date'
