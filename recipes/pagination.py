from rest_framework.pagination import PageNumberPagination as DRFPageNumberPagination


class PageNumberPagination(DRFPageNumberPagination):
    """?page=N&page_size=M; responses carry count, next, previous and results."""

    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100
