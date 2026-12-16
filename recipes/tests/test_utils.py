import io
import logging
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import django.core.mail as mail
import jwt
from django.conf import settings
from django.contrib.auth.hashers import PBKDF2PasswordHasher
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Avg, Count
from django.http import Http404
from django.test import override_settings
from django.urls import path
from django.utils import timezone
from PIL import Image
from rest_framework import exceptions, serializers, status
from rest_framework.authentication import BaseAuthentication
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, APITestCase
from rest_framework.views import APIView

import recipes.tests.media_utils as media_utils
import recipes.utils.exception as Exceptions
import recipes.utils.filtering as Filtering
import recipes.utils.permission as Permissions
import recipes.utils.security as Security
import recipes.utils.validation as Validation
import recipes.utils.verification as Verification
from recipes.models.recipe import Rating, Recipe, SubmitStatuses
from recipes.models.user import EmailRecord, User


class ForcedAuthentication(BaseAuthentication):
    """Authenticates every request as the given user; None means anonymous."""

    def __init__(self, user):
        self.user = user

    def authenticate(self, request):
        return (self.user, None) if self.user else None

    def authenticate_header(self, request):
        return 'Bearer'


class ExceptionView(APIView):
    def get(self, _, exception_type):
        match exception_type:
            case 'validation-error':
                raise serializers.ValidationError(
                    {
                        'name': ['has to be longer than 3 characters.'],
                        'non_field_errors': ['invalid email or password.'],
                    }
                )
            case 'content-limit-error':
                raise Exceptions.ContentLimitException({'limit': 10, 'hours': 1})
            case 'not-authenticated':
                raise exceptions.NotAuthenticated()
            case 'permission-denied':
                raise exceptions.PermissionDenied()
            case 'django-permission-denied':
                raise PermissionDenied()
            case 'banned':
                raise Exceptions.Banned()
            case 'not-found':
                raise Http404()
            case _:
                raise Exception('An internal error occurred.')


urlpatterns = [
    path('test/exceptions/<str:exception_type>', ExceptionView.as_view()),
]


@override_settings(ROOT_URLCONF='recipes.tests.test_utils')
class TestExceptionHandler(APITestCase):
    def setUp(self):
        self.log = logging.getLogger('recipes.utils.exception')
        self.original_log_level = self.log.level
        self.log.setLevel(logging.CRITICAL)

    def tearDown(self):
        self.log.setLevel(self.original_log_level)

    def test_validation_error(self):
        response: Response = self.client.get('/test/exceptions/validation-error')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data,
            {'name': ['has to be longer than 3 characters.'], 'non_field_errors': ['invalid email or password.']},
        )

    def test_content_limit_exception(self):
        response: Response = self.client.get('/test/exceptions/content-limit-error')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['detail'], {'limit': 10, 'hours': 1})

    def test_not_authenticated(self):
        response: Response = self.client.get('/test/exceptions/not-authenticated')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response['WWW-Authenticate'], 'Bearer')

    def test_permission_denied(self):
        for kind in ('permission-denied', 'django-permission-denied'):
            response: Response = self.client.get(f'/test/exceptions/{kind}')
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
            self.assertIn('detail', response.data)

    def test_banned_exception(self):
        response: Response = self.client.get('/test/exceptions/banned')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data['detail'], 'You have been banned.')

    def test_http_404_exception(self):
        response: Response = self.client.get('/test/exceptions/not-found')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertIn('detail', response.data)

    def test_internal_server_error(self):
        response: Response = self.client.get('/test/exceptions/internal-server-error')
        self.assertEqual(response.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(response.data, {'detail': 'Internal server error.'})


class TestSearchFunction(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create(email='user1@example.com', name='John Doe', email_verified_at=timezone.now())
        self.user2 = User.objects.create(email='user2@example.com', name='Jane Smith', email_verified_at=timezone.now())
        self.recipe1 = Recipe.objects.create(
            title='Spaghetti Bolognese',
            name='Pasta with Meat Sauce',
            prep_time=30,
            calories=600,
            submit_status=1,
            user=self.user1,
        )
        self.recipe2 = Recipe.objects.create(
            title='Chicken Curry',
            name='Spicy Chicken Curry',
            prep_time=45,
            calories=500,
            submit_status=1,
            user=self.user2,
        )
        self.recipe3 = Recipe.objects.create(
            title='Apple Pie', name='Sweet Apple Pie', prep_time=60, calories=450, submit_status=1, user=self.user1
        )
        self.recipe4 = Recipe.objects.create(
            title='Banana Bread',
            name='Moist Banana Bread',
            prep_time=75,
            calories=300,
            submit_status=1,
            user=self.user2,
        )
        self.qryset = Recipe.objects.all()

    def test_basic_keyword_match(self):
        field_names = ['title', 'name']
        search_string = 'Spaghetti'
        filtered_qryset = Filtering.search(self.qryset, field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Spaghetti Bolognese')

    def test_multiple_keywords(self):
        field_names = ['title', 'name']
        search_string = 'Sweet Pie'
        filtered_qryset = Filtering.search(self.qryset, field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Apple Pie')

    def test_case_insensitivity(self):
        field_names = ['title', 'name']
        search_string = 'chIcKeN'
        filtered_qryset = Filtering.search(self.qryset, field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Chicken Curry')

    def test_plural_and_possessive_endings(self):
        field_names = ['title', 'name']
        search_string = "Apples's Pies"
        filtered_qryset = Filtering.search(self.qryset, field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Apple Pie')

    def test_no_matches(self):
        field_names = ['title', 'name']
        search_string = 'Lasagna'
        filtered_qryset = Filtering.search(self.qryset, field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 0)

    def test_empty_search_string(self):
        field_names = ['title', 'name']
        search_string = ''
        filtered_qryset = Filtering.search(self.qryset, field_names, search_string)
        self.assertEqual(filtered_qryset.count(), self.qryset.count())

    def test_search_across_multiple_fields(self):
        field_names = ['title', 'name']
        search_string = 'Moist Bread'
        filtered_qryset = Filtering.search(self.qryset, field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Banana Bread')


class TestOrderByFunction(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create(email='user1@example.com', name='John Doe', email_verified_at=timezone.now())
        self.user2 = User.objects.create(email='user2@example.com', name='Jane Smith', email_verified_at=timezone.now())
        self.user3 = User.objects.create(email='user3@example.com', name='John Smith', email_verified_at=timezone.now())
        self.user4 = User.objects.create(email='user4@example.com', name='Jane Doe', email_verified_at=timezone.now())
        self.recipe1 = Recipe.objects.create(
            title='Spaghetti Bolognese',
            name='Pasta with Meat Sauce',
            prep_time=30,
            calories=600,
            submit_status=SubmitStatuses.ACCEPTED,
            created_at=timezone.now() - timedelta(days=5),
            user=self.user1,
        )
        self.recipe2 = Recipe.objects.create(
            title='Chicken Curry',
            name='Spicy Chicken Curry',
            prep_time=45,
            calories=500,
            submit_status=SubmitStatuses.ACCEPTED,
            created_at=timezone.now() - timedelta(days=10),
            user=self.user2,
        )
        self.recipe3 = Recipe.objects.create(
            title='Apple Pie',
            name='Sweet Apple Pie',
            prep_time=60,
            calories=450,
            submit_status=SubmitStatuses.ACCEPTED,
            created_at=timezone.now() - timedelta(days=2),
            user=self.user1,
        )
        self.recipe4 = Recipe.objects.create(
            title='Banana Bread',
            name='Moist Banana Bread',
            prep_time=75,
            calories=300,
            submit_status=SubmitStatuses.ACCEPTED,
            created_at=timezone.now() - timedelta(days=8),
            user=self.user2,
        )
        Rating.objects.create(
            recipe=self.recipe1, user=self.user1, stars=2, created_at=timezone.now() - timedelta(days=3)
        )
        Rating.objects.create(
            recipe=self.recipe1, user=self.user2, stars=5, created_at=timezone.now() - timedelta(days=4)
        )
        Rating.objects.create(
            recipe=self.recipe1, user=self.user3, stars=4, created_at=timezone.now() - timedelta(days=9)
        )
        Rating.objects.create(
            recipe=self.recipe2, user=self.user1, stars=5, created_at=timezone.now() - timedelta(days=3)
        )
        Rating.objects.create(
            recipe=self.recipe2, user=self.user2, stars=4, created_at=timezone.now() - timedelta(days=5)
        )
        Rating.objects.create(
            recipe=self.recipe2, user=self.user3, stars=1, created_at=timezone.now() - timedelta(days=11)
        )
        Rating.objects.create(
            recipe=self.recipe3, user=self.user1, stars=5, created_at=timezone.now() - timedelta(days=1)
        )
        Rating.objects.create(
            recipe=self.recipe3, user=self.user2, stars=4, created_at=timezone.now() - timedelta(days=8)
        )
        Rating.objects.create(
            recipe=self.recipe3, user=self.user3, stars=2, created_at=timezone.now() - timedelta(days=10)
        )
        Rating.objects.create(
            recipe=self.recipe3, user=self.user4, stars=5, created_at=timezone.now() - timedelta(days=9)
        )
        self.qryset = Recipe.objects.all()

    def test_order_by_simple_fields(self):
        vdata = {'order_by': ['name', '-title', 'calories', '-prep_time']}
        ordered_qryset = Filtering.order_by(self.qryset, vdata)
        expected_qryset = [self.recipe4, self.recipe1, self.recipe2, self.recipe3]
        self.assertEqual(list(ordered_qryset), list(expected_qryset))

    def test_order_by_with_time_window(self):
        vdata = {'order_by': ['-avg_rating'], 'order_time_window': 7}
        replace = {'avg_rating': (Avg, 'rating__stars', 'rating')}
        ordered_qryset = Filtering.order_by(self.qryset, vdata, **replace)
        expected_qryset = [self.recipe3, self.recipe2, self.recipe1, self.recipe4]
        self.assertEqual(list(ordered_qryset), list(expected_qryset))

    def test_order_by_multiple_with_time_window(self):
        vdata = {'order_by': ['-rating_count', '-avg_rating'], 'order_time_window': 7}
        replace = {'rating_count': (Count, 'rating', 'rating'), 'avg_rating': (Avg, 'rating__stars', 'rating')}
        ordered_qryset = Filtering.order_by(self.qryset, vdata, **replace)
        expected_qryset = [self.recipe2, self.recipe1, self.recipe3, self.recipe4]
        self.assertEqual(list(ordered_qryset), list(expected_qryset))

    def test_order_by_without_time_window(self):
        vdata = {'order_by': ['-rating_count', '-avg_rating']}
        replace = {'rating_count': (Count, 'rating', 'rating'), 'avg_rating': (Avg, 'rating__stars', 'rating')}
        self.qryset = self.qryset.annotate(rating_count=Count('rating'), avg_rating=Avg('rating__stars'))
        ordered_qryset = Filtering.order_by(self.qryset, vdata, **replace)
        expected_qryset = [self.recipe3, self.recipe1, self.recipe2, self.recipe4]
        self.assertEqual(list(ordered_qryset), list(expected_qryset))


class TestPaginateFunction(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create(email='user1@example.com', name='John Doe', email_verified_at=timezone.now())
        self.user2 = User.objects.create(email='user2@example.com', name='Jane Smith', email_verified_at=timezone.now())
        self.recipe1 = Recipe.objects.create(
            title='Spaghetti Bolognese',
            name='Pasta with Meat Sauce',
            prep_time=30,
            calories=600,
            submit_status=1,
            user=self.user1,
        )
        self.recipe2 = Recipe.objects.create(
            title='Chicken Curry',
            name='Spicy Chicken Curry',
            prep_time=45,
            calories=500,
            submit_status=1,
            user=self.user2,
        )
        self.recipe3 = Recipe.objects.create(
            title='Apple Pie', name='Sweet Apple Pie', prep_time=60, calories=450, submit_status=1, user=self.user1
        )
        self.recipe4 = Recipe.objects.create(
            title='Banana Bread',
            name='Moist Banana Bread',
            prep_time=75,
            calories=300,
            submit_status=1,
            user=self.user2,
        )
        self.qryset = Recipe.objects.all()

    def serialize_function(self, queryset):
        return [{'title': recipe.title} for recipe in queryset]

    def test_basic_pagination(self):
        vdata = {'page': 1, 'page_size': 2}
        result = Filtering.paginate(self.qryset, vdata, self.serialize_function)
        self.assertEqual(result['count'], self.qryset.count())
        self.assertEqual(result['page'], 1)
        self.assertEqual(result['page_size'], 2)
        self.assertEqual(len(result['results']), 2)
        self.assertEqual(result['results'][0]['title'], 'Spaghetti Bolognese')
        self.assertEqual(result['results'][1]['title'], 'Chicken Curry')

    def test_page_number_exceeds_total_pages(self):
        vdata = {'page': 3, 'page_size': 2}
        result = Filtering.paginate(self.qryset, vdata, self.serialize_function)
        self.assertEqual(result['count'], self.qryset.count())
        self.assertEqual(result['page'], 3)
        self.assertEqual(result['page_size'], 2)
        self.assertEqual(len(result['results']), 0)

    def test_page_size_zero(self):
        vdata = {'page': 1, 'page_size': 0}
        result = Filtering.paginate(self.qryset, vdata, self.serialize_function)
        self.assertEqual(result['count'], self.qryset.count())
        self.assertEqual(result['page'], 1)
        self.assertEqual(result['page_size'], 0)
        self.assertEqual(len(result['results']), 0)

    def test_less_than_page_size_results(self):
        vdata = {'page': 2, 'page_size': 3}
        result = Filtering.paginate(self.qryset, vdata, self.serialize_function)
        self.assertEqual(result['count'], self.qryset.count())
        self.assertEqual(result['page'], 2)
        self.assertEqual(result['page_size'], 3)
        self.assertEqual(len(result['results']), 1)
        self.assertEqual(result['results'][0]['title'], 'Banana Bread')

    def test_serialization_function(self):
        vdata = {'page': 1, 'page_size': 2}
        result = Filtering.paginate(self.qryset, vdata, self.serialize_function)
        expected_results = [{'title': recipe.title} for recipe in self.qryset[:2]]
        self.assertEqual(result['results'], expected_results)


@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestPermissions(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.admin_code = 'correct_admin_code'
        self.unverified_user = User.objects.create(
            email='unverified@example.com', name='Unverified User', moderator=False
        )
        self.user = User.objects.create(
            email='verified@example.com', name='Verified User', moderator=False, email_verified_at=timezone.now()
        )
        self.moderator_user = User.objects.create(
            email='moderator@example.com', name='Moderator User', moderator=True, email_verified_at=timezone.now()
        )

    def drf_request(self, user=None, admin_code=None):
        """A DRF request authenticated as user (or anonymous), optionally carrying an admin code."""
        extra = {'HTTP_ADMINCODE': admin_code} if admin_code else {}
        return Request(self.factory.get('', **extra), authenticators=[ForcedAuthentication(user)])

    def test_user_function(self):
        self.assertEqual(Permissions.user(self.drf_request(self.user)), self.user)
        self.assertEqual(Permissions.user(self.drf_request(self.unverified_user)), self.unverified_user)
        with self.assertRaises(exceptions.NotAuthenticated):
            Permissions.user(self.drf_request())

    def test_verified_function(self):
        self.assertEqual(Permissions.verified(self.drf_request(self.user)), self.user)
        with self.assertRaises(exceptions.PermissionDenied):
            Permissions.verified(self.drf_request(self.unverified_user))
        with self.assertRaises(exceptions.NotAuthenticated):
            Permissions.verified(self.drf_request())

    def test_is_admin_function(self):
        self.assertFalse(Permissions.is_admin(self.drf_request()))
        self.assertFalse(Permissions.is_admin(self.drf_request(admin_code='wrong_code')))
        self.assertTrue(Permissions.is_admin(self.drf_request(admin_code='TEST_ADMIN_CODE')))

    def test_is_admin_disabled_without_admin_code(self):
        for configured in (None, ''):
            with self.settings(APP_ADMIN_CODE=configured):
                self.assertFalse(Permissions.is_admin(self.drf_request()))
                self.assertFalse(Permissions.is_admin(self.drf_request(admin_code='TEST_ADMIN_CODE')))
                request = self.factory.get('', HTTP_ADMINCODE='')
                self.assertFalse(Permissions.is_admin(request))

    def test_admin_function(self):
        Permissions.admin(self.drf_request(admin_code='TEST_ADMIN_CODE'))
        Permissions.admin(self.drf_request(self.user, admin_code='TEST_ADMIN_CODE'))
        with self.assertRaises(exceptions.PermissionDenied):
            Permissions.admin(self.drf_request(self.user, admin_code='wrong_code'))
        with self.assertRaises(exceptions.NotAuthenticated):
            Permissions.admin(self.drf_request(admin_code='wrong_code'))

    def test_is_admin_or_moderator_function(self):
        self.assertTrue(Permissions.is_admin_or_moderator(self.drf_request(self.moderator_user)))
        self.assertFalse(Permissions.is_admin_or_moderator(self.drf_request(self.user)))
        self.assertFalse(Permissions.is_admin_or_moderator(self.drf_request()))
        self.assertTrue(Permissions.is_admin_or_moderator(self.drf_request(self.user, admin_code='TEST_ADMIN_CODE')))

    def test_admin_or_moderator_function(self):
        with self.assertRaises(exceptions.PermissionDenied):
            Permissions.admin_or_moderator(self.drf_request(self.user))
        with self.assertRaises(exceptions.NotAuthenticated):
            Permissions.admin_or_moderator(self.drf_request())
        self.assertEqual(Permissions.admin_or_moderator(self.drf_request(self.moderator_user)), self.moderator_user)
        Permissions.admin_or_moderator(self.drf_request(self.user, admin_code='TEST_ADMIN_CODE'))

    def test_user_id_function(self):
        self.assertEqual(Permissions.user_id(self.drf_request()), 'anon')
        self.assertEqual(Permissions.user_id(self.drf_request(self.user)), self.user.pk)
        self.assertEqual(Permissions.user_id(self.drf_request(self.user, admin_code='TEST_ADMIN_CODE')), 'admin')


class TestSecurity(APITestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        salt = PBKDF2PasswordHasher().salt()
        self.user = User.objects.create(
            email='test@example.com',
            name='Test User',
            password_hash=PBKDF2PasswordHasher().encode('password123', salt),
            details_iteration=1,
            email_verified_at=timezone.now(),
        )

    def test_generate_token(self):
        token = Security.generate_token(self.user, issue_for_days=7)
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=['HS256'])
        self.assertEqual(payload['id'], self.user.pk)
        self.assertEqual(payload['di'], self.user.details_iteration)
        self.assertTrue('exp' in payload)
        self.assertGreater(payload['exp'], timezone.now().timestamp())

    def test_check_password(self):
        self.assertTrue(Security.check_password(self.user, 'password123'))
        self.assertFalse(Security.check_password(self.user, 'wrongpassword'))

    def test_set_password(self):
        Security.set_password(self.user, 'newpassword')
        self.assertTrue(Security.check_password(self.user, 'newpassword'))
        self.assertFalse(Security.check_password(self.user, 'password123'))

    def authenticate(self, header=None):
        extra = {'HTTP_AUTHORIZATION': header} if header else {}
        return Security.JWTAuthentication().authenticate(self.factory.get('', **extra))

    def test_authenticate_valid_token(self):
        token = Security.generate_token(self.user, issue_for_days=7)
        user, payload = self.authenticate(f'Bearer {token}')
        self.assertEqual(user, self.user)
        self.assertEqual(payload['id'], self.user.pk)

    def test_authenticate_missing_or_other_scheme(self):
        self.assertIsNone(self.authenticate())
        self.assertIsNone(self.authenticate('Basic dXNlcjpwYXNz'))

    def test_authenticate_invalid_token(self):
        with self.assertRaises(exceptions.AuthenticationFailed):
            self.authenticate('Bearer invalidtoken')

    def test_authenticate_expired_token(self):
        token = Security.generate_token(self.user, issue_for_days=-1)
        with self.assertRaises(exceptions.AuthenticationFailed):
            self.authenticate(f'Bearer {token}')

    def test_authenticate_deleted_user(self):
        token = Security.generate_token(self.user, issue_for_days=7)
        self.user.delete()
        with self.assertRaises(exceptions.AuthenticationFailed):
            self.authenticate(f'Bearer {token}')

    def test_authenticate_banned_user(self):
        self.user.banned = True
        self.user.save()
        token = Security.generate_token(self.user, issue_for_days=7)
        with self.assertRaises(Exceptions.Banned):
            self.authenticate(f'Bearer {token}')

    def test_authenticate_user_details_changed(self):
        token = jwt.encode(
            {'id': self.user.pk, 'di': self.user.details_iteration + 1, 'exp': timezone.now() + timedelta(days=7)},
            settings.SECRET_KEY,
            algorithm='HS256',
        )
        with self.assertRaises(exceptions.AuthenticationFailed):
            self.authenticate(f'Bearer {token}')


class TestValidation(APITestCase):
    class DummySerializer(serializers.Serializer):
        name = serializers.CharField(max_length=100)
        age = serializers.IntegerField()

        def validate(self, data):
            if data['name'] == 'Invalid Name':
                raise serializers.ValidationError('Invalid Name')
            return data

    def setUp(self):
        self.user = User.objects.create(email='test@abc.com', name='Test User', email_verified_at=timezone.now())

    def test_photo_with_valid_image(self):
        file = io.BytesIO()
        image = Image.new('RGB', (100, 100), color='black')
        image.save(file, format='JPEG')
        file.seek(0)
        photo = SimpleUploadedFile('test_image.jpg', file.read(), content_type='image/jpeg')
        result = Validation.photo(photo)
        self.assertEqual(result, photo)

    def test_photo_with_invalid_suffix(self):
        invalid_photo = SimpleUploadedFile('invalid_image.txt', b'file_content', content_type='text/plain')
        with self.assertRaises(serializers.ValidationError):
            Validation.photo(invalid_photo)

    def test_photo_with_valid_suffix_but_invalid_data(self):
        invalid_photo = SimpleUploadedFile('invalid_image.png', b'not_really_an_image', content_type='image/png')
        with self.assertRaises(serializers.ValidationError):
            Validation.photo(invalid_photo)

    def test_order_by_with_valid_data(self):
        data = ['-name', 'calories']
        options = ['name', 'title', 'prep_time', 'calories']
        result = Validation.order_by(data, options)
        self.assertEqual(result, data)

    def test_order_by_with_invalid_data(self):
        data = ['-name', 'invalid']
        options = ['name', 'title', 'prep_time', 'calories']
        with self.assertRaises(serializers.ValidationError):
            Validation.order_by(data, options)

    def test_serializer_with_valid_data(self):
        data = {'name': 'Test Name', 'age': 25}
        ser = self.DummySerializer(data=data)
        result = Validation.serializer(ser)
        self.assertEqual(result, ser)

    def test_serializer_with_invalid_field_data(self):
        data = {'name': '', 'age': 'invalid'}
        ser = self.DummySerializer(data=data)
        with self.assertRaises(serializers.ValidationError) as context:
            Validation.serializer(ser)
        expected_errors = {'name': ['This field may not be blank.'], 'age': ['A valid integer is required.']}
        self.assertEqual(context.exception.detail, expected_errors)

    def test_serializer_with_non_field_error(self):
        data = {'name': 'Invalid Name', 'age': 25}
        ser = self.DummySerializer(data=data)
        with self.assertRaises(serializers.ValidationError) as context:
            Validation.serializer(ser)
        expected_errors = {'non_field_errors': ['Invalid Name']}
        self.assertEqual(context.exception.detail, expected_errors)

    def test_is_limited_within_limit(self):
        for idx in range(5):
            Recipe.objects.create(
                user=self.user,
                name=f'Test Recipe {idx}',
                title='Test Recipe Title',
                prep_time=10,
                calories=100,
                submit_status=0,
                deny_message='',
            )
        result = Validation.is_limited(self.user, Recipe, limit=(10, 24))
        self.assertFalse(result)

    def test_is_limited_exceeds_limit(self):
        for idx in range(15):
            Recipe.objects.create(
                user=self.user,
                name=f'Test Recipe {idx}',
                title='Test Recipe Title',
                prep_time=10,
                calories=100,
                submit_status=0,
                deny_message='',
            )
        result = Validation.is_limited(self.user, Recipe, limit=(10, 24))
        self.assertTrue(result)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
@override_settings(APP_FRONTEND_URL='https://frontend.example.com/')
class TestVerification(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='test@example.com', name='Test User', email_verified_at=timezone.now())

    def emailed_code(self, index: int) -> str:
        return parse_qs(urlparse(re.search(r'https://\S+', mail.outbox[index].body).group()).query)['code'][0]

    def test_verify_send(self):
        Verification.Email.send(self.user)
        Verification.PasswordReset.send(self.user)
        self.user.refresh_from_db()
        self.assertGreater(self.user.verification_code_expires_at, timezone.now())
        self.assertGreater(self.user.reset_code_expires_at, timezone.now())
        email_record_count = EmailRecord.objects.filter(user=self.user).count()
        self.assertEqual(email_record_count, 2)
        self.assertEqual(len(mail.outbox), 2)
        verification_code, reset_code = self.emailed_code(0), self.emailed_code(1)
        self.assertEqual(mail.outbox[0].subject, Verification.VerificationStrings.title)
        expected_url = f'https://frontend.example.com/verify-email?code={verification_code}'
        self.assertIn(expected_url, mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        expected_url = f'https://frontend.example.com/reset-password?user={self.user.pk}&code={reset_code}'
        self.assertEqual(mail.outbox[1].subject, Verification.ResetStrings.title)
        self.assertIn(expected_url, mail.outbox[1].body)
        self.assertEqual(mail.outbox[1].to, [self.user.email])
        # Only hashes are stored, and the emailed codes match them.
        self.assertNotIn(verification_code, self.user.verification_code_hash)
        self.assertNotIn(reset_code, self.user.reset_code_hash)
        self.assertTrue(self.user.check_code('verification', verification_code))
        self.assertTrue(self.user.check_code('reset', reset_code))

    def test_verify_valid_code(self):
        verification_code = self.user.issue_code('verification')
        reset_code = self.user.issue_code('reset')
        self.user.save()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_code('verification', verification_code))
        self.assertTrue(self.user.check_code('reset', reset_code))

    def test_verify_invalid_code(self):
        verification_code = self.user.issue_code('verification')
        self.user.issue_code('reset')
        self.user.save()
        self.assertFalse(self.user.check_code('verification', 'invalid code'))
        self.assertFalse(self.user.check_code('reset', 'invalid code'))
        # A code of one kind is not valid as the other kind.
        self.assertFalse(self.user.check_code('reset', verification_code))

    def test_verify_expired_code(self):
        verification_code = self.user.issue_code('verification')
        reset_code = self.user.issue_code('reset')
        self.user.verification_code_expires_at = timezone.now() - timedelta(hours=1)
        self.user.reset_code_expires_at = timezone.now() - timedelta(hours=1)
        self.user.save()
        self.assertFalse(self.user.check_code('verification', verification_code))
        self.assertFalse(self.user.check_code('reset', reset_code))

    def test_cleared_code_is_invalid(self):
        verification_code = self.user.issue_code('verification')
        self.user.clear_code('verification')
        self.assertFalse(self.user.check_code('verification', verification_code))
        self.assertFalse(self.user.check_code('verification', ''))


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestMedia(APITestCase):
    def tearDown(self):
        media_utils.delete_test_media()

    def test_upload_and_update_photo(self):
        initial_photo = media_utils.generate_test_image(color=(0, 0, 0))
        response: Response = self.client.post(
            '/user',
            data={
                'photo': initial_photo,
                'email': 'newuser@example.com',
                'name': 'New User',
                'password': 'newuse$rpassword',
            },
            format='multipart',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(email='newuser@example.com')
        initial_photo_path = user.photo.path
        with open(initial_photo_path, 'rb') as initial_file:
            initial_photo.seek(0)
            self.assertEqual(initial_file.read(), initial_photo.read())
        updated_photo = media_utils.generate_test_image(color=(255, 0, 0))
        headers = {'HTTP_AUTHORIZATION': f'Bearer {response.data["token"]}'}
        response: Response = self.client.put('/user', data={'photo': updated_photo}, format='multipart', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        user.refresh_from_db()
        updated_photo_path = user.photo.path
        with open(updated_photo_path, 'rb') as updated_file:
            updated_photo.seek(0)
            self.assertEqual(updated_file.read(), updated_photo.read())

    def test_access_uploaded_photo(self):
        photo = media_utils.generate_test_image(color=(0, 0, 0))
        user = User(email='newuser@example.com', name='New User')
        Security.set_password(user, 'newuse$rpassword')
        user.photo = photo
        user.save()
        user.refresh_from_db()
        response: Response = self.client.get(f'/media{user.photo.url}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        with open(user.photo.path, 'rb') as original_file:
            self.assertEqual(response.content, original_file.read())

    def test_path_traversal_attack(self):
        response: Response = self.client.get('/media/../recipes/settings.py')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_non_existent_file(self):
        response: Response = self.client.get('/media/user/non_existent_file.jpg')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
