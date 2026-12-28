from django.core.paginator import Page, Paginator
from django.db.models import QuerySet, Subquery
from rest_framework.pagination import PageNumberPagination


class ApiPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class IndexedCatalogPaginator(Paginator):
    """Page wide catalog rows through their ordered covering index at deep offsets."""

    def page(self, number):
        number = self.validate_number(number)
        bottom = (number - 1) * self.per_page
        top = bottom + self.per_page
        if top + self.orphans >= self.count:
            top = self.count
        if bottom < 1000 or not isinstance(self.object_list, QuerySet):
            return super().page(number)
        # Select only ordered keys in the offset scan, then fetch the page's
        # actual records in the same SQL statement and snapshot.
        keys = self.object_list.values("pk")[bottom:top]
        records = self.object_list.filter(pk__in=Subquery(keys))
        return Page(records, number, self)


class IndexedCatalogPagination(ApiPagination):
    django_paginator_class = IndexedCatalogPaginator
