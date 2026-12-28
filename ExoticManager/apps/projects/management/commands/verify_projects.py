"""Reconcile project dimensions in the persisted accounting sources."""
import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.businesses.models import Business
from apps.projects.models import Project, ProjectBudget
from apps.projects.services import project_performance


class Command(BaseCommand):
    help = "Comprueba las imputaciones contables y el resultado de todos los proyectos."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument('--business-id',type=UUID)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        scope=options.get('business_id')
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            cursor.execute('SELECT exotic_project_source_check(id) FROM ledger_accountingsource WHERE (%s::uuid IS NULL OR business_id=%s::uuid)',[scope,scope])
            cursor.fetchall()
            cursor.execute('SELECT greatest(coalesce(max(effective_date),current_date),current_date) FROM ledger_posting')
            cutoff=cursor.fetchone()[0] or timezone.localdate()
        companies=Business.objects.filter(pk=scope) if scope else Business.objects.all()
        if scope and not companies.exists():
            raise CommandError('Empresa no encontrada.')
        output=[]
        for company in companies:
            projects=[]
            for project in Project.objects.filter(business=company):
                report=project_performance(project,None,cutoff)
                projects.append({'project_id':str(project.pk),'name':project.name,'income_base':str(report.income_base),
                                 'expenses_base':str(report.expenses_base),'net_income_base':str(report.net_income_base)})
            output.append({'business_id':str(company.pk),'name':company.name,'budget_count':ProjectBudget.objects.filter(business=company).count(),'projects':projects})
        self.stdout.write(json.dumps({'businesses':output},ensure_ascii=False))
