"""Admin configuration for dashboard app."""

# Third-party imports (Django)
from django.contrib import admin

# Local imports
from .models import (
    ComponentCriteria,
    Dashboard,
    DashboardComponent,
    DashboardFolder,
    DefaultHomeLayoutOrder,
    DefaultHomeScopePreference,
)

# Register your dashboard models here.
admin.site.register(DashboardComponent)
admin.site.register(ComponentCriteria)
admin.site.register(DefaultHomeLayoutOrder)
admin.site.register(DefaultHomeScopePreference)


@admin.register(Dashboard)
class DashboardAdmin(admin.ModelAdmin):
    """Admin configuration for Dashboard."""

    filter_horizontal = ("favourited_by",)


@admin.register(DashboardFolder)
class DashboardFolderAdmin(admin.ModelAdmin):
    """Admin configuration for DashboardFolder."""

    filter_horizontal = ("favourited_by",)
