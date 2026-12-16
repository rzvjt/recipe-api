from unittest import expectedFailure

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

import recipes.utils.security as security
from recipes.models.recipe import Rating, Recipe, SubmitStatuses
from recipes.models.user import User


class TestListQueryCounts(APITestCase):
    """
    The number of queries a list endpoint runs must not grow with the number of rows it returns.

    Both tests are expected to fail until the N+1 queries in the list serializers are fixed
    (per-row lookups for photo, favoured, liked and the nested user/recipe). Measured when
    added: recipes 6 queries for 1 row vs 33 for 10, ratings 8 vs 53. When they start
    passing, unittest reports an unexpected success and the run fails: remove @expectedFailure.
    """

    def setUp(self):
        self.viewer = User.objects.create(email='viewer@example.com', name='Viewer', email_verified_at=timezone.now())
        self.headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.viewer)}'}

    def create_rows(self, start: int, stop: int):
        for i in range(start, stop):
            author = User.objects.create(
                email=f'author{i}@example.com', name=f'Author {i}', email_verified_at=timezone.now()
            )
            recipe = Recipe.objects.create(
                user=author,
                name=f'Recipe {i}',
                title=f'Recipe title {i}',
                prep_time=10,
                calories=100,
                submit_status=SubmitStatuses.ACCEPTED,
            )
            Rating.objects.create(user=author, recipe=recipe, stars=4, content='Tasty enough for me.')

    def count_queries(self, url: str):
        with CaptureQueriesContext(connection) as context:
            response = self.client.get(url, {'page': 1, 'page_size': 50}, **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return len(context.captured_queries), response.data['count']

    def assert_constant_queries(self, url: str):
        self.create_rows(0, 1)
        queries_for_one, count = self.count_queries(url)
        self.assertEqual(count, 1)
        self.create_rows(1, 10)
        queries_for_ten, count = self.count_queries(url)
        self.assertEqual(count, 10)
        self.assertEqual(queries_for_ten, queries_for_one)

    @expectedFailure
    def test_recipe_filter(self):
        self.assert_constant_queries('/recipe/filter/paged')

    @expectedFailure
    def test_rating_filter(self):
        self.assert_constant_queries('/rating/filter/paged')
