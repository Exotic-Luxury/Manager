from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.projects.models import Project, ProjectBudget

admin.site.register(Project, ReadOnlyAdmin)
admin.site.register(ProjectBudget, ReadOnlyAdmin)
