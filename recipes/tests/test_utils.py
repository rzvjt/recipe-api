import logging
import re
import shutil
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import django.core.mail as mail
import jwt
from django.conf import settings
from django.contrib.auth.hashers import PBKDF2PasswordHasher
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import override_settings
from django.urls import path
from django.utils import timezone
from rest_framework import exceptions, serializers, status
from rest_framework.authentication import BaseAuthentication
from rest_framework.generics import ListAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, APITestCase
from rest_framework.views import APIView

import recipes.tests.media_utils as media_utils
import recipes.utils.exception as Exceptions
import recipes.utils.security as Security
import recipes.utils.verification as Verification
from recipes.filters import NormalizedSearchFilter
from recipes.models.recipe import Recipe
from recipes.models.user import EmailRecord, User
from recipes.permissions import IsAdmin, IsAdminOrModerator, IsUser, IsVerified, is_admin, is_moderator
from recipes.serializers.user import UserSmallData
from recipes.views.base import actor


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


class PaginatedUserView(ListAPIView):
    queryset = User.objects.order_by('pk')
    serializer_class = UserSmallData
    filter_backends = []


urlpatterns = [
    path('test/exceptions/<str:exception_type>', ExceptionView.as_view()),
    path('test-pagination', PaginatedUserView.as_view()),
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


class TestNormalizedSearch(APITestCase):
    """recipes.filters.NormalizedSearchFilter: every term must match one of the fields, normalised."""

    def setUp(self):
        self.user1 = User.objects.create(email='user1@example.com', name='John Doe', email_verified_at=timezone.now())
        self.user2 = User.objects.create(email='user2@example.com', name='Jane Smith', email_verified_at=timezone.now())
        self.recipe1 = Recipe.objects.create(
            title='Spaghetti Bolognese',
            name='Pasta with Meat Sauce',
            prep_time=30,
            calories=600,
            user=self.user1,
        )
        self.recipe2 = Recipe.objects.create(
            title='Chicken Curry',
            name='Spicy Chicken Curry',
            prep_time=45,
            calories=500,
            user=self.user2,
        )
        self.recipe3 = Recipe.objects.create(
            title='Apple Pie', name='Sweet Apple Pie', prep_time=60, calories=450, user=self.user1
        )
        self.recipe4 = Recipe.objects.create(
            title='Banana Bread',
            name='Moist Banana Bread',
            prep_time=75,
            calories=300,
            user=self.user2,
        )
        self.qryset = Recipe.objects.all()

    def search(self, field_names, search_string):
        view = SimpleNamespace(search_fields=field_names)
        request = Request(APIRequestFactory().get('', {'search': search_string}))
        return NormalizedSearchFilter().filter_queryset(request, self.qryset, view)

    def test_basic_keyword_match(self):
        field_names = ['title', 'name']
        search_string = 'Spaghetti'
        filtered_qryset = self.search(field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Spaghetti Bolognese')

    def test_multiple_keywords(self):
        field_names = ['title', 'name']
        search_string = 'Sweet Pie'
        filtered_qryset = self.search(field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Apple Pie')

    def test_case_insensitivity(self):
        field_names = ['title', 'name']
        search_string = 'chIcKeN'
        filtered_qryset = self.search(field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Chicken Curry')

    def test_plural_and_possessive_endings(self):
        field_names = ['title', 'name']
        search_string = "Apples's Pies"
        filtered_qryset = self.search(field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Apple Pie')

    def test_no_matches(self):
        field_names = ['title', 'name']
        search_string = 'Lasagna'
        filtered_qryset = self.search(field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 0)

    def test_empty_search_string(self):
        field_names = ['title', 'name']
        search_string = ''
        filtered_qryset = self.search(field_names, search_string)
        self.assertEqual(filtered_qryset.count(), self.qryset.count())

    def test_search_across_multiple_fields(self):
        field_names = ['title', 'name']
        search_string = 'Moist Bread'
        filtered_qryset = self.search(field_names, search_string)
        self.assertEqual(filtered_qryset.count(), 1)
        self.assertEqual(filtered_qryset.first().title, 'Banana Bread')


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

    def allows(self, permission, request):
        return permission().has_permission(request, None)

    def test_is_user(self):
        self.assertTrue(self.allows(IsUser, self.drf_request(self.user)))
        self.assertTrue(self.allows(IsUser, self.drf_request(self.unverified_user)))
        self.assertFalse(self.allows(IsUser, self.drf_request()))

    def test_is_verified(self):
        self.assertTrue(self.allows(IsVerified, self.drf_request(self.user)))
        self.assertFalse(self.allows(IsVerified, self.drf_request(self.unverified_user)))
        self.assertFalse(self.allows(IsVerified, self.drf_request()))

    def test_is_admin_function(self):
        self.assertFalse(is_admin(self.drf_request()))
        self.assertFalse(is_admin(self.drf_request(admin_code='wrong_code')))
        self.assertTrue(is_admin(self.drf_request(admin_code='TEST_ADMIN_CODE')))

    def test_is_admin_disabled_without_admin_code(self):
        for configured in (None, ''):
            with self.settings(APP_ADMIN_CODE=configured):
                self.assertFalse(is_admin(self.drf_request()))
                self.assertFalse(is_admin(self.drf_request(admin_code='TEST_ADMIN_CODE')))
                self.assertFalse(is_admin(self.factory.get('', HTTP_ADMINCODE='')))

    def test_is_admin(self):
        self.assertTrue(self.allows(IsAdmin, self.drf_request(admin_code='TEST_ADMIN_CODE')))
        self.assertTrue(self.allows(IsAdmin, self.drf_request(self.user, admin_code='TEST_ADMIN_CODE')))
        self.assertFalse(self.allows(IsAdmin, self.drf_request(self.moderator_user)))
        self.assertFalse(self.allows(IsAdmin, self.drf_request(self.user, admin_code='wrong_code')))

    def test_is_admin_or_moderator(self):
        self.assertTrue(self.allows(IsAdminOrModerator, self.drf_request(self.moderator_user)))
        self.assertTrue(self.allows(IsAdminOrModerator, self.drf_request(self.user, admin_code='TEST_ADMIN_CODE')))
        self.assertFalse(self.allows(IsAdminOrModerator, self.drf_request(self.user)))
        self.assertFalse(self.allows(IsAdminOrModerator, self.drf_request()))
        self.assertTrue(is_moderator(self.drf_request(self.moderator_user)))
        self.assertFalse(is_moderator(self.drf_request()))

    def test_actor_in_logs(self):
        self.assertEqual(actor(self.drf_request(self.user)), str(self.user.pk))
        self.assertEqual(actor(self.drf_request(self.user, admin_code='TEST_ADMIN_CODE')), 'admin')

    def test_unauthenticated_is_401_and_unauthorized_is_403(self):
        """Through a view: DRF answers 401 when no credentials were sent, 403 when they were not enough."""
        recipe_url = '/recipes/'
        response = self.client.post(recipe_url, {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {Security.generate_token(self.unverified_user)}'}
        response = self.client.post(recipe_url, {}, format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


@override_settings(ROOT_URLCONF='recipes.tests.test_utils')
class TestPagination(APITestCase):
    """recipes.pagination.PageNumberPagination through a plain list view."""

    def setUp(self):
        User.objects.bulk_create(User(email=f'user{i}@example.com', name=f'User {i}') for i in range(105))

    def get(self, **params):
        return self.client.get('/test-pagination', params)

    def test_pages(self):
        response = self.get(page_size=50, page=2)
        self.assertEqual(response.data['count'], 105)
        self.assertEqual(len(response.data['results']), 50)
        self.assertIn('page=3', response.data['next'])
        self.assertNotIn('page=', response.data['previous'])  # DRF leaves page=1 out
        response = self.get(page_size=50, page=3)
        self.assertEqual(len(response.data['results']), 5)
        self.assertIsNone(response.data['next'])

    def test_default_and_maximum_page_size(self):
        self.assertEqual(len(self.get().data['results']), 20)
        self.assertEqual(len(self.get(page_size=1000).data['results']), 100)

    def test_page_past_the_end_is_not_found(self):
        self.assertEqual(self.get(page=99).status_code, status.HTTP_404_NOT_FOUND)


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


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestPhotoUploads(APITestCase):
    """DRF's ImageField opens every upload with Pillow; a file that isn't an image is a 400 on that field."""

    def tearDown(self):
        media_utils.delete_test_media()

    def register(self, photo):
        data = {'email': 'new@example.com', 'name': 'New User', 'password': 'newuse$rpassword', 'photo': photo}
        return self.client.post('/users/', data, format='multipart')

    def test_valid_image(self):
        self.assertEqual(self.register(media_utils.generate_test_image()).status_code, status.HTTP_201_CREATED)

    def test_not_an_image(self):
        for name, content in (('photo.txt', b'file_content'), ('photo.png', b'not_really_an_image')):
            response = self.register(SimpleUploadedFile(name, content))
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, name)
            self.assertIn('photo', response.data)
        self.assertFalse(User.objects.exists())


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
@override_settings(APP_FRONTEND_URL='https://frontend.example.com/')
class TestVerification(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='test@example.com', name='Test User', email_verified_at=timezone.now())

    def emailed_code(self, index: int) -> str:
        return parse_qs(urlparse(re.search(r'https://\S+', mail.outbox[index].body).group()).query)['code'][0]

    def test_verify_send(self):
        Verification.send_verification_email(self.user)
        Verification.send_password_reset_email(self.user)
        self.user.refresh_from_db()
        self.assertGreater(self.user.verification_code_expires_at, timezone.now())
        self.assertGreater(self.user.reset_code_expires_at, timezone.now())
        email_record_count = EmailRecord.objects.filter(user=self.user).count()
        self.assertEqual(email_record_count, 2)
        self.assertEqual(len(mail.outbox), 2)
        verification_code, reset_code = self.emailed_code(0), self.emailed_code(1)
        self.assertEqual(mail.outbox[0].subject, Verification.VERIFICATION_SUBJECT)
        expected_url = f'https://frontend.example.com/verify-email?code={verification_code}'
        self.assertIn(expected_url, mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        expected_url = f'https://frontend.example.com/reset-password?user={self.user.pk}&code={reset_code}'
        self.assertEqual(mail.outbox[1].subject, Verification.RESET_SUBJECT)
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
            '/users/',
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
        response: Response = self.client.patch(
            '/users/me/', data={'photo': updated_photo}, format='multipart', **headers
        )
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
        response: Response = self.client.get(user.photo.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(user.photo.url.startswith('/media/'))
        self.assertEqual(response['Content-Type'], 'image/jpeg')
        with open(user.photo.path, 'rb') as original_file:
            self.assertEqual(b''.join(response.streaming_content), original_file.read())

    def test_api_returns_servable_urls(self):
        response = self.client.post(
            '/users/',
            {
                'email': 'new@example.com',
                'name': 'New',
                'password': 'newuse$rpassword',
                'photo': media_utils.generate_test_image(),
            },
            format='multipart',
        )
        response = self.client.get(f'/users/{response.data["id"]}/')
        self.assertTrue(response.data['photo'].startswith('http://testserver/media/user/'))
        self.assertEqual(self.client.get(response.data['photo']).status_code, status.HTTP_200_OK)

    def test_path_traversal_attack(self):
        for url in ('/media/../recipes/settings.py', '/media/%2E%2E/config/settings.py', '/media//etc/passwd'):
            response: Response = self.client.get(url)
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND, url)

    def test_sibling_directory_with_same_prefix(self):
        # The old check compared string prefixes, so test_media_evil/ passed as being inside test_media/.
        sibling = media_utils.TEST_MEDIA_ROOT.parent / f'{media_utils.TEST_MEDIA_ROOT.name}_evil'
        sibling.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, sibling)
        (sibling / 'secret.txt').write_text('secret')
        media_utils.TEST_MEDIA_ROOT.mkdir(exist_ok=True)
        response: Response = self.client.get(f'/media/../{sibling.name}/secret.txt')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_only_get_and_head(self):
        self.assertEqual(self.client.post('/media/user/x.jpg').status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_non_existent_file(self):
        response: Response = self.client.get('/media/user/non_existent_file.jpg')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
