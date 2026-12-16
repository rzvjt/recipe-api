from datetime import timedelta

from django.db.models import Avg, Count, Q
from django.test import override_settings
from django.urls import path
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.generics import ListAPIView
from rest_framework.test import APITestCase

from recipes.filters import WindowedOrderingFilter
from recipes.models.recipe import Rating, Recipe, SubmitStatuses
from recipes.models.user import User
from recipes.pagination import PageNumberPagination


class RecipeIdSerializer(serializers.ModelSerializer):
    class Meta:
        model = Recipe
        fields = ('id',)


class RecipeListView(ListAPIView):
    serializer_class = RecipeIdSerializer
    filter_backends = [WindowedOrderingFilter]
    pagination_class = PageNumberPagination
    windowed_ordering = {
        'rating_count': lambda since: Count('rating', filter=Q(rating__created_at__gte=since), distinct=True),
        'avg_rating': lambda since: Avg('rating__stars', filter=Q(rating__created_at__gte=since)),
    }

    def get_queryset(self):
        return Recipe.objects.annotate(rating_count=Count('rating', distinct=True), avg_rating=Avg('rating__stars'))

    def get_ordering_fields(self, request):
        fields = ['name', 'title', 'calories', 'prep_time', 'rating_count', 'avg_rating']
        return fields + ['created_at'] if request.query_params.get('staff') else fields


urlpatterns = [path('recipes/', RecipeListView.as_view())]


@override_settings(ROOT_URLCONF='recipes.tests.test_filters')
class TestWindowedOrderingFilter(APITestCase):
    def setUp(self):
        users = [
            User.objects.create(email=f'user{i}@example.com', name=f'User {i}', email_verified_at=timezone.now())
            for i in range(4)
        ]
        now = timezone.now()

        def recipe(name, title, prep_time, calories, days_ago):
            return Recipe.objects.create(
                name=name,
                title=title,
                prep_time=prep_time,
                calories=calories,
                submit_status=SubmitStatuses.ACCEPTED,
                created_at=now - timedelta(days=days_ago),
                user=users[0],
            )

        self.recipe1 = recipe('Pasta with Meat Sauce', 'Spaghetti Bolognese', 30, 600, 5)
        self.recipe2 = recipe('Spicy Chicken Curry', 'Chicken Curry', 45, 500, 10)
        self.recipe3 = recipe('Sweet Apple Pie', 'Apple Pie', 60, 450, 2)
        self.recipe4 = recipe('Moist Banana Bread', 'Banana Bread', 75, 300, 8)
        ratings = {
            self.recipe1: [(2, 3), (5, 4), (4, 9)],
            self.recipe2: [(5, 3), (4, 5), (1, 11)],
            self.recipe3: [(5, 1), (4, 8), (2, 10), (5, 9)],
        }
        for rated, entries in ratings.items():
            for user, (stars, days_ago) in zip(users, entries, strict=False):
                Rating.objects.create(recipe=rated, user=user, stars=stars, created_at=now - timedelta(days=days_ago))

    def ids(self, **params):
        response = self.client.get('/recipes/', params)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return [row['id'] for row in response.data['results']]

    def test_simple_fields(self):
        expected = [self.recipe4, self.recipe1, self.recipe2, self.recipe3]
        self.assertEqual(self.ids(ordering='name,-title,calories,-prep_time'), [r.pk for r in expected])

    def test_aggregates_without_window(self):
        expected = [self.recipe3, self.recipe1, self.recipe2, self.recipe4]
        self.assertEqual(self.ids(ordering='-rating_count,-avg_rating'), [r.pk for r in expected])

    def test_window_recomputes_aggregates(self):
        # Last 7 days: recipe2 has 2 ratings averaging 4.5, recipe1 2 averaging 3.5, recipe3 1 of 5 stars.
        expected = [self.recipe2, self.recipe1, self.recipe3, self.recipe4]
        self.assertEqual(self.ids(ordering='-rating_count,-avg_rating', window=7), [r.pk for r in expected])

    def test_nulls_sort_lowest(self):
        # recipe4 has no ratings in the window (avg is NULL): last when descending, first when ascending.
        descending = self.ids(ordering='-avg_rating', window=7)
        self.assertEqual(descending, [r.pk for r in [self.recipe3, self.recipe2, self.recipe1, self.recipe4]])
        self.assertEqual(self.ids(ordering='avg_rating', window=7)[0], self.recipe4.pk)

    def test_ties_are_broken_by_pk(self):
        Recipe.objects.update(calories=100)
        self.assertEqual(self.ids(ordering='calories'), sorted(self.ids(ordering='calories')))

    def test_invalid_field_is_rejected(self):
        response = self.client.get('/recipes/', {'ordering': 'name,password_hash'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('ordering', response.data)

    def test_fields_can_depend_on_request(self):
        self.assertEqual(self.client.get('/recipes/', {'ordering': 'created_at'}).status_code, 400)
        self.assertEqual(self.client.get('/recipes/', {'ordering': 'created_at', 'staff': 1}).status_code, 200)

    def test_invalid_window_is_rejected(self):
        for window in ('0', '-3', 'week'):
            response = self.client.get('/recipes/', {'ordering': '-rating_count', 'window': window})
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, window)
            self.assertIn('window', response.data)


@override_settings(ROOT_URLCONF='recipes.tests.test_filters')
class TestPageNumberPagination(APITestCase):
    def setUp(self):
        user = User.objects.create(email='user@example.com', name='User')
        for i in range(25):
            Recipe.objects.create(name=f'Recipe {i}', title=f'Recipe title {i}', prep_time=1, calories=1, user=user)

    def test_default_page(self):
        response = self.client.get('/recipes/', {'ordering': 'name'})
        self.assertEqual(response.data['count'], 25)
        self.assertEqual(len(response.data['results']), 20)
        self.assertIsNone(response.data['previous'])
        self.assertIn('page=2', response.data['next'])

    def test_page_size_and_last_page(self):
        response = self.client.get('/recipes/', {'ordering': 'name', 'page': 3, 'page_size': 10})
        self.assertEqual(len(response.data['results']), 5)
        self.assertIsNone(response.data['next'])

    def test_page_size_is_capped(self):
        response = self.client.get('/recipes/', {'ordering': 'name', 'page_size': 1000})
        self.assertEqual(len(response.data['results']), 25)
        self.assertEqual(PageNumberPagination.max_page_size, 100)

    def test_without_ordering_pages_are_stable(self):
        first = self.client.get('/recipes/').data['results']
        second = self.client.get('/recipes/', {'page': 2}).data['results']
        ids = [row['id'] for row in first + second]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), 25)

    def test_page_out_of_range(self):
        response = self.client.get('/recipes/', {'ordering': 'name', 'page': 9})
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
