from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, APITestCase

import recipes.tests.media_utils as media_utils
import recipes.utils.security as security
from recipes.models.categorical import Category
from recipes.models.recipe import Recipe
from recipes.models.user import EmailRecord, User
from recipes.throttling import RecipeQuota


@override_settings(STORAGES=media_utils.TEST_STORAGES, MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(APP_LIMIT_RECIPES=(2, 24))
class TestRecipeQuota(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.user)}'}
        self.category = Category.objects.create(name='Category', photo=media_utils.generate_test_image())

    def tearDown(self):
        media_utils.delete_test_media()

    def create_recipe(self, **overrides):
        data = {'name': 'Recipe', 'title': 'Recipe title long enough', 'prep_time': 5, 'calories': 50}
        data['categories'] = [self.category.pk]
        return self.client.post('/recipes/', data={**data, **overrides}, format='json', **self.headers)

    def existing_recipe(self, created_at=None):
        return Recipe.objects.create(
            user=self.user,
            name='Old',
            title='Old recipe title',
            prep_time=5,
            calories=5,
            created_at=created_at or timezone.now(),
        )

    def test_rejected_request_does_not_use_quota(self):
        self.existing_recipe()
        self.assertEqual(self.create_recipe(title='short').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.create_recipe().status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.create_recipe().status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_deleting_content_frees_quota(self):
        recipes = [self.existing_recipe(), self.existing_recipe()]
        self.assertEqual(self.create_recipe().status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        recipes[0].delete()
        self.assertEqual(self.create_recipe().status_code, status.HTTP_201_CREATED)

    def test_rows_outside_window_do_not_count(self):
        self.existing_recipe(created_at=timezone.now() - timedelta(hours=25))
        self.existing_recipe()
        self.assertEqual(self.create_recipe().status_code, status.HTTP_201_CREATED)

    def test_retry_after_is_when_oldest_row_ages_out(self):
        self.existing_recipe(created_at=timezone.now() - timedelta(hours=20))
        self.existing_recipe(created_at=timezone.now() - timedelta(hours=1))
        response = self.create_recipe()
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertAlmostEqual(int(response['Retry-After']), 4 * 3600, delta=60)

    @override_settings(APP_LIMIT_RECIPES=(1, 24))
    def test_retry_after_when_limit_was_lowered(self):
        # Three rows against a limit of one: the count must drop below one, so all three have to age out
        # and the wait follows the newest row.
        for hours_ago in (20, 10, 1):
            self.existing_recipe(created_at=timezone.now() - timedelta(hours=hours_ago))
        response = self.create_recipe()
        self.assertAlmostEqual(int(response['Retry-After']), 23 * 3600, delta=60)

    def test_only_creation_is_limited(self):
        recipe = self.existing_recipe()
        self.existing_recipe()
        response = self.client.patch(f'/recipes/{recipe.pk}/', data={'name': 'Renamed'}, format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @override_settings(APP_LIMIT_RECIPES_MODERATOR=(3, 24))
    def test_moderators_have_their_own_limit(self):
        self.user.moderator = True
        self.user.save()
        self.existing_recipe()
        self.existing_recipe()
        self.assertEqual(self.create_recipe().status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.create_recipe().status_code, status.HTTP_429_TOO_MANY_REQUESTS)


@override_settings(APP_LIMIT_EMAIL_CODES=(1, 1))
@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class TestEmailCodeQuota(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User')
        self.other = User.objects.create(email='other@example.com', name='Other User')

    def test_password_reset_is_counted_per_recipient(self):
        reset = lambda email: self.client.post('/auth/password-reset/', data={'email': email}, format='json')  # noqa: E731
        self.assertEqual(reset('user@example.com').status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(reset('user@example.com').status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(reset('other@example.com').status_code, status.HTTP_204_NO_CONTENT)
        # Unknown addresses send nothing, so they are never limited (and do not reveal which emails exist).
        self.assertEqual(reset('nobody@example.com').status_code, status.HTTP_204_NO_CONTENT)

    def test_request_without_email_is_not_limited(self):
        for data in ({}, {'email': ['user@example.com']}):
            response = self.client.post('/auth/password-reset/', data=data, format='json')
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_expired_records_are_cleaned_up(self):
        EmailRecord.objects.create(user=self.user, created_at=timezone.now() - timedelta(hours=2))
        self.client.post('/auth/password-reset/', data={'email': 'other@example.com'}, format='json')
        self.assertFalse(EmailRecord.objects.filter(user=self.user).exists())


class TestQuotaWithoutSlots(APITestCase):
    @override_settings(APP_LIMIT_RECIPES=(0, 24))
    def test_zero_limit_blocks_without_retry_after(self):
        user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        request = APIRequestFactory().post('/recipes/')
        drf_request = Request(request)
        drf_request.user = user
        throttle = RecipeQuota()
        self.assertFalse(throttle.allow_request(drf_request, None))
        self.assertIsNone(throttle.wait())
