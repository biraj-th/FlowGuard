"""Pagination for every list endpoint (FR11, Week 10)."""

from rest_framework import pagination


class PageNumberPagination(pagination.PageNumberPagination):
    """?page=2&page_size=50. 20 per page by default, at most 100, so no
    client can ask for the whole audit chain in one response."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
