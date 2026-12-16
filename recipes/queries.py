"""Reusable annotations. Aggregates are correlated subqueries, so combining several never multiplies rows."""

from django.db.models import Avg, Count, FloatField, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce

from recipes.models.recipe import Rating, Recipe, SubmitStatuses
from recipes.models.user import UserReport


def _aggregate(queryset, group_by: str, aggregate, output_field):
    return Subquery(
        queryset.order_by().values(group_by).annotate(value=aggregate).values('value')[:1], output_field=output_field
    )


def _count(queryset, group_by: str):
    return Coalesce(_aggregate(queryset, group_by, Count('pk'), IntegerField()), 0)


def published_recipes(since=None):
    recipes = Recipe.objects.filter(user=OuterRef('pk'), submit_status=SubmitStatuses.ACCEPTED)
    return recipes.filter(created_at__gte=since) if since else recipes


def ratings_received(since=None):
    """Ratings on the user's published recipes."""
    ratings = Rating.objects.filter(recipe__user=OuterRef('pk'), recipe__submit_status=SubmitStatuses.ACCEPTED)
    return ratings.filter(created_at__gte=since) if since else ratings


def user_recipe_count(since=None):
    return _count(published_recipes(since), 'user')


def user_rating_count(since=None):
    return _count(ratings_received(since), 'recipe__user')


def user_avg_rating(since=None):
    """Average stars received; NULL when there are no ratings (not 0, which would be a real score)."""
    return _aggregate(ratings_received(since), 'recipe__user', Avg('stars'), FloatField())


def user_report_count(since=None):
    reports = UserReport.objects.filter(reported=OuterRef('pk'))
    return _count(reports.filter(created_at__gte=since) if since else reports, 'reported')


def user_stats(staff: bool = False):
    stats = {
        'recipe_count': user_recipe_count(),
        'rating_count': user_rating_count(),
        'avg_rating': user_avg_rating(),
    }
    return {**stats, 'report_count': user_report_count()} if staff else stats
