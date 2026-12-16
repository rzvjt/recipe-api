from datetime import timedelta

from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter


class WindowedOrderingFilter(OrderingFilter):
    """
    ?ordering=-rating_count,name with three additions to DRF's OrderingFilter:

    - ?window=N (days) recomputes the fields a view lists in `windowed_ordering` over the last N days only,
      e.g. "most rated this week". Each entry maps a field to a function building its annotation from the
      start of the window.
    - Unknown fields are a 400 instead of being ignored; views can vary the allowed fields per request with
      get_ordering_fields(request) (e.g. moderator-only fields).
    - NULLs sort as the lowest value on every database, and pk breaks ties so pages are stable.
    """

    window_param = 'window'

    def get_valid_fields(self, queryset, view, context=None):
        if hasattr(view, 'get_ordering_fields'):
            return [(field, field) for field in view.get_ordering_fields(self.request)]
        return super().get_valid_fields(queryset, view, context or {})

    def get_ordering(self, request, queryset, view):
        self.request = request
        return super().get_ordering(request, queryset, view)

    def remove_invalid_fields(self, queryset, fields, view, request):
        valid = {name for name, _ in self.get_valid_fields(queryset, view, {'request': request})}
        invalid = [field for field in fields if field.lstrip('-') not in valid]
        if invalid:
            raise ValidationError({self.ordering_param: [f'invalid ordering fields: {", ".join(invalid)}.']})
        return fields

    def get_window_days(self, request):
        value = request.query_params.get(self.window_param)
        if value is None:
            return None
        if not value.isdigit() or int(value) < 1:
            raise ValidationError({self.window_param: ['must be a whole number of days, at least 1.']})
        return int(value)

    def filter_queryset(self, request, queryset, view):
        ordering = self.get_ordering(request, queryset, view)
        days = self.get_window_days(request)
        if not ordering:
            return queryset if queryset.ordered else queryset.order_by('pk')
        windowed = getattr(view, 'windowed_ordering', {})
        if days is not None:
            since = timezone.now() - timedelta(days=days)
            for position, field in enumerate(ordering):
                name = field.lstrip('-')
                if name in windowed:
                    queryset = queryset.annotate(**{f'{name}_in_window': windowed[name](since)})
                    ordering[position] = field.replace(name, f'{name}_in_window')
        if not any(field.lstrip('-') == 'pk' for field in ordering):
            ordering = [*ordering, 'pk']
        return queryset.order_by(*[_nulls_lowest(field) for field in ordering])


def _nulls_lowest(field: str):
    if field.startswith('-'):
        return F(field[1:]).desc(nulls_last=True)
    return F(field).asc(nulls_first=True)
