"""Reusable annotations. Aggregates are correlated subqueries, so combining several never multiplies rows."""

from django.db.models import (
    Avg,
    BooleanField,
    Count,
    DecimalField,
    Exists,
    F,
    FloatField,
    Func,
    IntegerField,
    OuterRef,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce

from recipes.models.categorical import UserIngredient
from recipes.models.recipe import Rating, Recipe, RecipeIngredient, RecipePhoto, SubmitStatuses
from recipes.models.user import User, UserReport


def _aggregate(queryset, group_by: str, aggregate, output_field):
    return Subquery(
        queryset.order_by().values(group_by).annotate(value=aggregate).values('value')[:1], output_field=output_field
    )


def _count(queryset, group_by: str):
    return Coalesce(_aggregate(queryset, group_by, Count('pk'), IntegerField()), 0)


def _total(queryset):
    """COUNT(*) over the whole (correlated) queryset, with no GROUP BY to get wrong across joins."""
    counted = queryset.order_by().annotate(total=Func(F('pk'), function='COUNT')).values('total')
    return Coalesce(Subquery(counted, output_field=IntegerField()), 0)


def _since(queryset, since, field='created_at'):
    return queryset.filter(**{f'{field}__gte': since}) if since else queryset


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


# Categories and ingredients. `user` is the requesting user, or None for anonymous requests.


def category_recipe_count(since=None):
    """Published recipes in the category."""
    recipes = Recipe.objects.filter(categories=OuterRef('pk'), submit_status=SubmitStatuses.ACCEPTED)
    return _total(_since(recipes, since))


def category_stats(user=None):
    if user is None:
        return {
            'recipe_count': category_recipe_count(),
            'self_recipe_count': Value(0),
            'favoured': Value(None, output_field=BooleanField()),
        }
    return {
        'recipe_count': category_recipe_count(),
        'self_recipe_count': _total(Recipe.objects.filter(categories=OuterRef('pk'), user=user)),
        'favoured': Exists(User.objects.filter(pk=user.pk, fav_categories=OuterRef('pk'))),
    }


def ingredient_recipe_count(since=None):
    """Published recipes using the ingredient."""
    uses = RecipeIngredient.objects.filter(ingredient=OuterRef('pk'), recipe__submit_status=SubmitStatuses.ACCEPTED)
    return _total(_since(uses, since, 'recipe__created_at'))


def ingredient_stats(user=None):
    amount_field = DecimalField(max_digits=10, decimal_places=2)
    if user is None:
        return {
            'recipe_count': ingredient_recipe_count(),
            'self_recipe_count': Value(0),
            'self_amount': Value(None, output_field=amount_field),
        }
    owned = UserIngredient.objects.filter(ingredient=OuterRef('pk'), user=user)
    return {
        'recipe_count': ingredient_recipe_count(),
        'self_recipe_count': _total(RecipeIngredient.objects.filter(ingredient=OuterRef('pk'), recipe__user=user)),
        'self_amount': Subquery(owned.values('amount')[:1], output_field=amount_field),
    }


# Recipes.


def recipe_rating_count(since=None):
    return _total(_since(Rating.objects.filter(recipe=OuterRef('pk')), since))


def recipe_avg_rating(since=None):
    """NULL without ratings, as for users."""
    return _aggregate(_since(Rating.objects.filter(recipe=OuterRef('pk')), since), 'recipe', Avg('stars'), FloatField())


def recipe_stats(user=None):
    """For lists: rating stats, the first photo's file name, and whether the user favoured it."""
    cover = RecipePhoto.objects.filter(recipe=OuterRef('pk')).order_by('number').values('photo')[:1]
    favoured = (
        Exists(User.objects.filter(pk=user.pk, fav_recipes=OuterRef('pk')))
        if user
        else Value(None, output_field=BooleanField())
    )
    return {
        'rating_count': recipe_rating_count(),
        'avg_rating': recipe_avg_rating(),
        'cover': Subquery(cover),
        'favoured': favoured,
    }


def recipe_detail_stats():
    return {'favoured_count': _total(Recipe.favoured_by.through.objects.filter(recipe=OuterRef('pk')))}


def missing_ingredients(recipe, user, servings: int):
    """The recipe's ingredient rows the user doesn't have enough of; `recipe` may be an OuterRef."""
    needed = F('amount') * Value(servings, output_field=DecimalField())
    enough = UserIngredient.objects.filter(user=user, ingredient=OuterRef('ingredient'), amount__gte=OuterRef('needed'))
    rows = RecipeIngredient.objects.filter(recipe=recipe).annotate(needed=needed)
    return rows.filter(~Exists(enough))


# Ratings.


def rating_stats(user=None):
    liked = (
        Exists(User.objects.filter(pk=user.pk, liked_ratings=OuterRef('pk')))
        if user
        else Value(None, output_field=BooleanField())
    )
    return {'like_count': _total(Rating.liked_by.through.objects.filter(rating=OuterRef('pk'))), 'liked': liked}
