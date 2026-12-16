import re
from datetime import timedelta

import django_filters
from django import forms
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter, SearchFilter

import recipes.queries as queries
from recipes.models.categorical import Category, Ingredient, UserIngredient
from recipes.models.recipe import Rating, Recipe, SubmitStatuses
from recipes.models.user import User
from recipes.permissions import is_admin, is_moderator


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


class NormalizedSearchFilter(SearchFilter):
    """
    DRF's SearchFilter (?search=..., every term must match one of the view's search_fields) with light
    normalisation of the terms: lower-cased, possessive "'s" and plural "s" endings stripped (repeatedly, so
    "apples's" is "apple"), so "Jack's tacos" finds "Jack Taco".
    """

    def get_search_terms(self, request):
        terms = (re.sub(r"(?:'?s)+$", '', term.lower()) for term in super().get_search_terms(request))
        return [term for term in terms if term]


class UserFilterSet(django_filters.FilterSet):
    moderator = django_filters.BooleanFilter(method='filter_moderator')

    class Meta:
        model = User
        fields = ['moderator']

    def filter_moderator(self, queryset, name, value):
        # Who is a moderator is admin-only information; for everyone else the filter is ignored.
        if value is not None and is_admin(self.request):
            return queryset.filter(moderator=value)
        return queryset


class _PersonalFilterSet(django_filters.FilterSet):
    """Filters about the requesting user's own data; ignored for anonymous requests."""

    def user(self):
        user = self.request.user if self.request else None
        return user if isinstance(user, User) else None


class CategoryFilterSet(_PersonalFilterSet):
    favoured = django_filters.BooleanFilter(method='filter_favoured')

    class Meta:
        model = Category
        fields = ['favoured']

    def filter_favoured(self, queryset, name, value):
        if value is None or self.user() is None:
            return queryset
        return queryset.filter(favoured=value)  # annotated by queries.category_stats


class IngredientFilterSet(_PersonalFilterSet):
    owned = django_filters.BooleanFilter(method='filter_owned')
    used = django_filters.BooleanFilter(method='filter_used')

    class Meta:
        model = Ingredient
        fields = ['owned', 'used']

    def filter_owned(self, queryset, name, value):
        if value is None or self.user() is None:
            return queryset
        owned = Exists(UserIngredient.objects.filter(user=self.user(), ingredient=OuterRef('pk')))
        return queryset.filter(owned if value else ~owned)

    def filter_used(self, queryset, name, value):
        """In any of the user's own recipes, published or not."""
        if value is None or self.user() is None:
            return queryset
        return queryset.filter(self_recipe_count__gt=0) if value else queryset.filter(self_recipe_count=0)


class IntegerFilter(django_filters.NumberFilter):
    field_class = forms.IntegerField


class IntegerInFilter(django_filters.BaseInFilter, IntegerFilter):
    """?categories=1,2,3"""


class RecipeFilterSet(_PersonalFilterSet):
    """
    Lists published recipes by default. ?submit_status= picks another status where the requester may see it:
    any status of their own recipes (with ?user=<their id>), submitted ones for moderators and admins.
    """

    user = IntegerFilter(field_name='user')
    submit_status = django_filters.ChoiceFilter(choices=SubmitStatuses.choices, method='filter_noop')
    categories = IntegerInFilter(method='filter_categories')
    prep_time_limit = IntegerFilter(field_name='prep_time', lookup_expr='lte', min_value=0)
    servings = IntegerFilter(method='filter_noop', min_value=1)
    calories_limit = IntegerFilter(method='filter_calories', min_value=0)
    favoured = django_filters.BooleanFilter(method='filter_favoured')
    favourite_category = django_filters.BooleanFilter(method='filter_favourite_category')
    sufficient_ingredients = django_filters.BooleanFilter(method='filter_sufficient_ingredients')

    class Meta:
        model = Recipe
        fields = []

    def servings_value(self) -> int:
        return self.form.cleaned_data.get('servings') or 1

    def filter_queryset(self, queryset):
        wanted = self.form.cleaned_data.get('submit_status') or SubmitStatuses.ACCEPTED
        user = self.user()
        if user is not None and self.form.cleaned_data.get('user') == user.pk:
            allowed = set(SubmitStatuses.values)
        elif is_admin(self.request) or is_moderator(self.request):
            allowed = {SubmitStatuses.SUBMITTED, SubmitStatuses.ACCEPTED}
        else:
            allowed = {SubmitStatuses.ACCEPTED}
        if wanted not in allowed:
            raise ValidationError({'submit_status': ['invalid submit_status value.']})
        return super().filter_queryset(queryset.filter(submit_status=wanted))

    def filter_noop(self, queryset, name, value):
        return queryset  # read by filter_queryset or other filters

    def filter_categories(self, queryset, name, value):
        if not value:
            return queryset
        in_categories = Recipe.categories.through.objects.filter(recipe=OuterRef('pk'), category__in=value)
        return queryset.filter(Exists(in_categories))

    def filter_calories(self, queryset, name, value):
        """calories_limit is for all servings together; recipes store calories per serving."""
        return queryset.filter(calories__lte=value / self.servings_value())

    def filter_favoured(self, queryset, name, value):
        if value is None or self.user() is None:
            return queryset
        return queryset.filter(favoured=value)  # annotated by queries.recipe_stats

    def filter_favourite_category(self, queryset, name, value):
        if not value or self.user() is None:
            return queryset
        favourite = Recipe.categories.through.objects.filter(recipe=OuterRef('pk'), category__favoured_by=self.user())
        return queryset.filter(Exists(favourite))

    def filter_sufficient_ingredients(self, queryset, name, value):
        """Recipes the user can cook right now for the requested servings."""
        if not value or self.user() is None:
            return queryset
        return queryset.filter(~Exists(queries.missing_ingredients(OuterRef('pk'), self.user(), self.servings_value())))


class RatingFilterSet(_PersonalFilterSet):
    recipe = IntegerFilter(field_name='recipe')
    user = IntegerFilter(field_name='user')
    liked = django_filters.BooleanFilter(method='filter_liked')
    has_content = django_filters.BooleanFilter(method='filter_has_content')

    class Meta:
        model = Rating
        fields = []

    def filter_queryset(self, queryset):
        # Star-only ratings are left out unless asked for with ?has_content=false.
        if self.form.cleaned_data.get('has_content') is None:
            queryset = self.filter_has_content(queryset, 'has_content', True)
        return super().filter_queryset(queryset)

    def filter_liked(self, queryset, name, value):
        if value is None or self.user() is None:
            return queryset
        return queryset.filter(liked=value)  # annotated by queries.rating_stats

    def filter_has_content(self, queryset, name, value):
        """true: ratings with text or a photo; false: all of them."""
        if not value:
            return queryset
        return queryset.filter(Q(content__isnull=False) & ~Q(content='') | Q(photo__isnull=False) & ~Q(photo=''))
