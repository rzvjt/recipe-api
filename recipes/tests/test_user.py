from django.conf import settings
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APITestCase

import recipes.tests.media_utils as media_utils
import recipes.utils.security as security
from recipes.models.recipe import Rating, Recipe, SubmitStatuses
from recipes.models.user import User, UserReport
from recipes.tests.helpers import api_datetime, api_url, assert_quota_exceeded


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class TestUserCUD(APITestCase):
    def setUp(self):
        self.user = User(email='test@example.com', name='Test User')
        security.set_password(self.user, 'testpassword')
        self.user.save()
        self.token = security.generate_token(self.user)

    def tearDown(self):
        media_utils.delete_test_media()

    def test_create_user(self):
        photo = media_utils.generate_test_image()
        response: Response = self.client.post(
            '/users/',
            data={
                'photo': photo,
                'email': 'newuser@example.com',
                'name': 'New User',
                'about': 'About New User',
                'password': 'newuserpassword',
            },
            format='multipart',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        new_user = User.objects.get(email='newuser@example.com')
        self.assertEqual(response.data['id'], new_user.pk)
        self.assertIn('token', response.data)
        self.assertEqual(new_user.name, 'New User')
        self.assertEqual(new_user.about, 'About New User')
        self.assertTrue(security.check_password(new_user, 'newuserpassword'))
        self.assertFalse(new_user.is_verified)
        self.assertNotEqual(new_user.verification_code_hash, '')
        self.assertIsNotNone(new_user.verification_code_expires_at)

    def test_update_user(self):
        photo = media_utils.generate_test_image()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.patch(
            '/users/me/',
            data={'photo': photo, 'name': 'Updated Name', 'about': 'Updated About'},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['name'], 'Updated Name')
        self.assertEqual(response.data['email'], 'test@example.com')
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, 'Updated Name')
        self.assertEqual(self.user.about, 'Updated About')

    def test_delete_user(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.delete('/users/me/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(email='test@example.com').exists())

    def test_update_user_unauthenticated(self):
        response: Response = self.client.patch(
            '/users/me/', data={'name': 'Updated Name', 'about': 'Updated About'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.name, 'Updated Name')
        self.assertNotEqual(self.user.about, 'Updated About')

    def test_delete_user_unauthenticated(self):
        response: Response = self.client.delete('/users/me/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertTrue(User.objects.filter(email='test@example.com').exists())


@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestModeratorChange(APITestCase):
    def setUp(self):
        self.regular_user = User(email='user@example.com', name='Regular User')
        security.set_password(self.regular_user, 'userpassword')
        self.regular_user.save()
        self.banned_user = User(email='banned@example.com', name='Banned User', banned=True)
        security.set_password(self.banned_user, 'bannedpassword')
        self.banned_user.save()

    def test_change_moderator_status(self):
        headers = {'HTTP_ADMINCODE': 'TEST_ADMIN_CODE'}
        url = f'/users/{self.regular_user.pk}/moderator/'
        for _ in range(2):  # granting twice keeps it granted
            response: Response = self.client.put(url, format='json', **headers)
            self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
            self.regular_user.refresh_from_db()
            self.assertTrue(self.regular_user.moderator)
        response: Response = self.client.delete(url, format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.regular_user.refresh_from_db()
        self.assertFalse(self.regular_user.moderator)

    def test_change_moderator_status_non_admin(self):
        headers = {'HTTP_ADMINCODE': 'wrong_code'}
        response: Response = self.client.put(f'/users/{self.regular_user.pk}/moderator/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_change_moderator_status_banned_user(self):
        headers = {'HTTP_ADMINCODE': 'TEST_ADMIN_CODE'}
        response: Response = self.client.put(f'/users/{self.banned_user.pk}/moderator/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class TestReport(APITestCase):
    def setUp(self):
        self.reporting_user = User.objects.create(
            email='reporting_user@example.com', name='Reporting User', email_verified_at=timezone.now()
        )
        self.reporting_token = security.generate_token(self.reporting_user)
        self.reported_user = User.objects.create(
            email='reported_user@example.com', name='Reported User', email_verified_at=timezone.now()
        )
        self.banned_user = User.objects.create(
            email='banned_user@example.com', name='Banned User', banned=True, email_verified_at=timezone.now()
        )

    def test_successful_report(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.reporting_token}'}
        response: Response = self.client.post(f'/users/{self.reported_user.pk}/report/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(UserReport.objects.filter(user=self.reporting_user, reported=self.reported_user).exists())

    def test_duplicate_report(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.reporting_token}'}
        response: Response = self.client.post(f'/users/{self.reported_user.pk}/report/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        response: Response = self.client.post(f'/users/{self.reported_user.pk}/report/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['user already reported.']}
        self.assertEqual(response.data, expected_data)

    def test_report_creation_limit_exceeded(self):
        for i in range(settings.APP_LIMIT_REPORTS[0]):
            new_reported_user = User.objects.create(
                email=f'reported_user_{i}@example.com', name=f'Reported User {i}', email_verified_at=timezone.now()
            )
            UserReport.objects.create(user=self.reporting_user, reported=new_reported_user)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.reporting_token}'}
        new_reported_user = User.objects.create(
            email='another_user@example.com', name='Another User', email_verified_at=timezone.now()
        )
        response: Response = self.client.post(f'/users/{new_reported_user.pk}/report/', format='json', **headers)
        assert_quota_exceeded(self, response, limit=15, hours=24)

    def test_report_banned_user(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.reporting_token}'}
        response: Response = self.client.post(f'/users/{self.banned_user.pk}/report/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestUserBan(APITestCase):
    def setUp(self):
        self.moderator_user = User.objects.create(
            email='moderator_user@example.com', name='Moderator User', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator_user)
        self.another_moderator = User.objects.create(
            email='moderator2@example.com', name='Another Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.regular_user = User.objects.create(
            email='regular_user@example.com', name='Regular User', email_verified_at=timezone.now()
        )
        self.recipe = Recipe.objects.create(
            user=self.regular_user, name='Recipe', title='Title', prep_time=10, calories=10
        )

    def test_successful_ban_by_admin(self):
        headers = {'HTTP_ADMINCODE': 'TEST_ADMIN_CODE'}
        response: Response = self.client.post(f'/users/{self.regular_user.pk}/ban/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(pk=self.regular_user.pk).exists())
        banned_user = User.objects.filter(email='regular_user@example.com', banned=True).first()
        self.assertIsNotNone(banned_user)
        self.assertNotEqual(banned_user.pk, self.regular_user.pk)
        self.assertFalse(Recipe.objects.filter(user=banned_user).exists())

    def test_successful_ban_by_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(f'/users/{self.regular_user.pk}/ban/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(pk=self.regular_user.pk).exists())
        banned_user = User.objects.filter(email='regular_user@example.com', banned=True).first()
        self.assertIsNotNone(banned_user)
        self.assertNotEqual(banned_user.pk, self.regular_user.pk)
        self.assertFalse(Recipe.objects.filter(user=banned_user).exists())

    def test_attempt_ban_moderator_by_another_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(f'/users/{self.another_moderator.pk}/ban/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_successful_ban_moderator_by_admin(self):
        headers = {'HTTP_ADMINCODE': 'TEST_ADMIN_CODE'}
        response: Response = self.client.post(f'/users/{self.another_moderator.pk}/ban/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(pk=self.another_moderator.pk).exists())
        banned_user = User.objects.filter(email='moderator2@example.com', banned=True).first()
        self.assertIsNotNone(banned_user)
        self.assertNotEqual(banned_user.pk, self.another_moderator.pk)
        self.assertFalse(banned_user.moderator)

    def test_attempt_ban_already_banned_user(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(f'/users/{self.regular_user.pk}/ban/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        response: Response = self.client.post(f'/users/{self.regular_user.pk}/ban/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestDismissReports(APITestCase):
    def setUp(self):
        self.moderator_user = User.objects.create(
            email='moderator_user@example.com', name='Moderator User', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator_user)
        self.regular_user = User.objects.create(
            email='regular_user@example.com', name='Regular User', email_verified_at=timezone.now()
        )
        self.another_moderator = User.objects.create(
            email='moderator2@example.com', name='Another Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.banned_user = User.objects.create(
            email='banned_user@example.com', name='Banned User', banned=True, email_verified_at=timezone.now()
        )
        self.report1 = UserReport.objects.create(user=self.moderator_user, reported=self.another_moderator)
        self.report2 = UserReport.objects.create(user=self.another_moderator, reported=self.regular_user)

    def test_successful_dismiss_reports_by_admin(self):
        headers = {'HTTP_ADMINCODE': 'TEST_ADMIN_CODE'}
        response: Response = self.client.delete(f'/users/{self.regular_user.pk}/reports/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(UserReport.objects.filter(reported=self.regular_user).exists())

    def test_successful_dismiss_reports_by_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/users/{self.regular_user.pk}/reports/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(UserReport.objects.filter(reported=self.regular_user).exists())

    def test_attempt_dismiss_reports_for_moderator_by_another_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(
            f'/users/{self.another_moderator.pk}/reports/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(UserReport.objects.filter(reported=self.another_moderator).exists())

    def test_successful_dismiss_reports_for_moderator_by_admin(self):
        UserReport.objects.create(user=self.regular_user, reported=self.another_moderator)
        headers = {'HTTP_ADMINCODE': 'TEST_ADMIN_CODE'}
        response: Response = self.client.delete(
            f'/users/{self.another_moderator.pk}/reports/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(UserReport.objects.filter(reported=self.another_moderator).exists())

    def test_attempt_dismiss_reports_for_banned_user(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/users/{self.banned_user.pk}/reports/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestUserDetail(APITestCase):
    def setUp(self):
        self.regular_user = User.objects.create(
            email='regular_user@example.com',
            name='Regular User',
            photo=media_utils.generate_test_image(),
            email_verified_at=timezone.now(),
        )
        self.moderator_user = User.objects.create(
            email='moderator_user@example.com', name='Moderator User', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator_user)
        self.recipe1 = Recipe.objects.create(
            user=self.regular_user,
            name='Recipe 1',
            title='Recipe 1 Title',
            submit_status=SubmitStatuses.ACCEPTED,
            prep_time=100,
            calories=10,
        )
        self.recipe2 = Recipe.objects.create(
            user=self.regular_user,
            name='Recipe 2',
            title='Recipe 2 Title',
            submit_status=SubmitStatuses.ACCEPTED,
            prep_time=10,
            calories=100,
        )
        Rating.objects.create(user=self.regular_user, recipe=self.recipe1, stars=4)
        Rating.objects.create(user=self.regular_user, recipe=self.recipe2, stars=5)
        self.report1 = UserReport.objects.create(user=self.moderator_user, reported=self.regular_user)

    def tearDown(self):
        media_utils.delete_test_media()

    def test_regular_user_request(self):
        response: Response = self.client.get(f'/users/{self.regular_user.pk}/', format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        expected_data = {
            'id': self.regular_user.pk,
            'photo': api_url(self.regular_user.photo.url),
            'name': self.regular_user.name,
            'created_at': api_datetime(self.regular_user.created_at),
            'about': self.regular_user.about,
            'rating_count': 2,
            'recipe_count': 2,
            'avg_rating': 4.5,
        }
        self.assertEqual(response.data, expected_data)

    def test_moderator_request(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.get(f'/users/{self.regular_user.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        expected_data = {
            'id': self.regular_user.pk,
            'photo': api_url(self.regular_user.photo.url),
            'name': self.regular_user.name,
            'created_at': api_datetime(self.regular_user.created_at),
            'about': self.regular_user.about,
            'email': self.regular_user.email,
            'moderator': self.regular_user.moderator,
            'rating_count': 2,
            'recipe_count': 2,
            'avg_rating': 4.5,
            'report_count': 1,
        }
        self.assertEqual(response.data, expected_data)

    def test_request_for_non_existent_user(self):
        response: Response = self.client.get('/users/99999/', format='json')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_request_for_banned_user(self):
        banned_user = User.objects.create(
            email='banned_user@example.com', name='Banned User', banned=True, email_verified_at=timezone.now()
        )
        response: Response = self.client.get(f'/users/{banned_user.pk}/', format='json')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestUserSelfDetail(APITestCase):
    def setUp(self):
        self.regular_user = User.objects.create(
            email='regular_user@example.com', name='Regular User', photo=media_utils.generate_test_image()
        )
        self.regular_user_token = security.generate_token(self.regular_user)
        self.other_user = User.objects.create(
            email='other_user@example.com', name='Other User', email_verified_at=timezone.now()
        )
        self.recipe1 = Recipe.objects.create(
            user=self.regular_user,
            name='Recipe 1',
            title='Recipe 1 Title',
            submit_status=SubmitStatuses.ACCEPTED,
            prep_time=100,
            calories=10,
        )
        Rating.objects.create(user=self.regular_user, recipe=self.recipe1, stars=4)
        Rating.objects.create(user=self.other_user, recipe=self.recipe1, stars=1)

    def tearDown(self):
        media_utils.delete_test_media()

    def test_self_detail(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.regular_user_token}'}
        response: Response = self.client.get('/users/me/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        expected_data = {
            'id': self.regular_user.pk,
            'photo': api_url(self.regular_user.photo.url),
            'name': self.regular_user.name,
            'created_at': api_datetime(self.regular_user.created_at),
            'about': self.regular_user.about,
            'email': self.regular_user.email,
            'moderator': self.regular_user.moderator,
            'rating_count': 2,
            'recipe_count': 1,
            'avg_rating': 2.5,
            'verified': False,
        }
        self.assertEqual(response.data, expected_data)
        self.assertRegex(response.data['created_at'], r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$')

    def test_self_detail_verified_user(self):
        self.regular_user.email_verified_at = timezone.now()
        self.regular_user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.regular_user_token}'}
        response: Response = self.client.get('/users/me/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['verified'])

    def test_self_detail_unauthenticated(self):
        response: Response = self.client.get('/users/me/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class TestUserStats(APITestCase):
    def setUp(self):
        self.author = User.objects.create(email='author@example.com', name='Author')
        self.rater = User.objects.create(email='rater@example.com', name='Rater')

    def recipe(self, submit_status=SubmitStatuses.ACCEPTED):
        return Recipe.objects.create(
            user=self.author, name='Recipe', title='Title', prep_time=10, calories=10, submit_status=submit_status
        )

    def test_recipe_count_counts_only_published_recipes(self):
        self.recipe()
        for submit_status in (SubmitStatuses.UNSUBMITTED, SubmitStatuses.SUBMITTED, SubmitStatuses.DENIED):
            self.recipe(submit_status)
        response: Response = self.client.get(f'/users/{self.author.pk}/', format='json')
        self.assertEqual(response.data['recipe_count'], 1)

    def test_avg_rating_counts_repeated_stars(self):
        # 5, 5, 1 averages 3.67; averaging distinct values would give 3.0.
        for i, stars in enumerate((5, 5, 1)):
            rater = User.objects.create(email=f'rater{i}@example.com', name='Rater')
            Rating.objects.create(user=rater, recipe=self.recipe(), stars=stars)
        response: Response = self.client.get(f'/users/{self.author.pk}/', format='json')
        self.assertAlmostEqual(response.data['avg_rating'], 11 / 3)
        self.assertEqual(response.data['rating_count'], 3)

    def test_avg_rating_is_null_without_ratings(self):
        response: Response = self.client.get(f'/users/{self.author.pk}/', format='json')
        self.assertIsNone(response.data['avg_rating'])
        self.assertEqual(response.data['rating_count'], 0)


class TestReportSelf(APITestCase):
    def test_cannot_report_yourself(self):
        user = User.objects.create(email='user@example.com', name='User')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(user)}'}
        response: Response = self.client.post(f'/users/{user.pk}/report/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['you cannot report yourself.']})
        self.assertFalse(UserReport.objects.exists())


class TestBanPermissions(APITestCase):
    def test_regular_user_cannot_ban(self):
        user = User.objects.create(email='user@example.com', name='User')
        target = User.objects.create(email='target@example.com', name='Target')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(user)}'}
        response: Response = self.client.post(f'/users/{target.pk}/ban/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(User.objects.filter(pk=target.pk, banned=False).exists())


@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestModeratorFilter(APITestCase):
    def test_admin_can_list_non_moderators(self):
        regular = User.objects.create(email='user@example.com', name='User')
        User.objects.create(email='mod@example.com', name='Moderator', moderator=True)
        response: Response = self.client.get('/users/', {'moderator': 'false'}, HTTP_ADMINCODE='TEST_ADMIN_CODE')
        self.assertEqual([row['id'] for row in response.data['results']], [regular.pk])
        # Anyone else gets the filter ignored.
        response = self.client.get('/users/', {'moderator': 'false'})
        self.assertEqual(response.data['count'], 2)


class TestEmptyText(APITestCase):
    def test_missing_about_is_an_empty_string(self):
        user = User.objects.create(email='user@example.com', name='User')
        self.assertEqual(self.client.get(f'/users/{user.pk}/').data['about'], '')
