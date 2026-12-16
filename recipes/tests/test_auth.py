from datetime import timedelta

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APITestCase

import recipes.utils.security as security
from recipes.models.user import EmailRecord, User
from recipes.tests.helpers import assert_quota_exceeded


class TestToken(APITestCase):
    def setUp(self):
        self.user = User(email='test@example.com', name='Test User')
        security.set_password(self.user, 'testpassword')
        self.user.save()
        self.old_token = security.generate_token(self.user)

    def test_valid_token(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.old_token}'}
        response: Response = self.client.post('/auth/token/', **headers, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {response.data["token"]}'}
        response: Response = self.client.post('/auth/token/', **headers, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_invalid_token(self):
        headers = {'HTTP_AUTHORIZATION': 'Bearer invalidtoken'}
        response: Response = self.client.post('/auth/token/', **headers, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn('token', response.data)

    def test_missing_token(self):
        response: Response = self.client.post('/auth/token/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response['WWW-Authenticate'], 'Bearer')

    def test_invalid_token_on_public_endpoint(self):
        # Public endpoints serve anonymous requests, but a token that is sent must be valid.
        response: Response = self.client.get('/categories/', format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        headers = {'HTTP_AUTHORIZATION': 'Bearer invalidtoken'}
        response: Response = self.client.get('/categories/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_token_revoked_by_password_change(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.old_token}'}
        response: Response = self.client.patch(
            '/auth/credentials/',
            data={'password': 'testpassword', 'new_password': 'new$assword9'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        response: Response = self.client.post('/auth/token/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data['detail'], 'Token has been revoked.')


class TestLogin(APITestCase):
    def setUp(self):
        self.user = User(email='test@example.com', name='Test User')
        security.set_password(self.user, 'testpassword')
        self.user.save()

    def test_valid_credentials(self):
        response: Response = self.client.post(
            '/auth/login/', data={'email': 'test@example.com', 'password': 'testpassword'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)

    def test_invalid_email(self):
        response: Response = self.client.post(
            '/auth/login/', data={'email': 'wrongemail@example.com', 'password': 'testpassword'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['invalid email or password.']}
        self.assertEqual(response.data, expected_data)

    def test_login_invalid_password(self):
        response: Response = self.client.post(
            '/auth/login/', data={'email': 'test@example.com', 'password': 'wrongpassword'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['invalid email or password.']}
        self.assertEqual(response.data, expected_data)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class TestUpdate(APITestCase):
    def setUp(self):
        self.user = User(email='test@example.com', name='Test User')
        security.set_password(self.user, 'testpassword')
        self.user.save()
        self.token = security.generate_token(self.user)

    def test_update_email(self):
        self.user.email_verified_at = timezone.now()
        self.user.save()
        new_email = 'newemail@example.com'
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.patch(
            '/auth/credentials/', data={'password': 'testpassword', 'email': new_email}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)
        previous_di = self.user.details_iteration
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, new_email)
        self.assertEqual(self.user.details_iteration, previous_di + 1)
        # A new address has to be verified again.
        self.assertFalse(self.user.is_verified)
        self.assertNotEqual(self.user.verification_code_hash, '')

    def test_update_password(self):
        new_password = 'new$assword'
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.patch(
            '/auth/credentials/',
            data={'password': 'testpassword', 'new_password': new_password},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)
        previous_di = self.user.details_iteration
        self.user.refresh_from_db()
        self.assertTrue(security.check_password(self.user, new_password))
        self.assertEqual(self.user.details_iteration, previous_di + 1)

    def test_update_password_and_email(self):
        new_email = 'newemail@example.com'
        new_password = 'new$assword'
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.patch(
            '/auth/credentials/',
            data={'password': 'testpassword', 'email': new_email, 'new_password': new_password},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)
        previous_di = self.user.details_iteration
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, new_email)
        self.assertTrue(security.check_password(self.user, new_password))
        self.assertEqual(self.user.details_iteration, previous_di + 1)

    def test_invalid_password(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.patch(
            '/auth/credentials/',
            data={'password': 'wrongpassword', 'email': 'newemail@example.com'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        previous_di = self.user.details_iteration
        previous_email = self.user.email
        self.user.refresh_from_db()
        expected_data = {'password': ['invalid password.']}
        self.assertEqual(response.data, expected_data)
        self.assertEqual(self.user.email, previous_email)
        self.assertEqual(self.user.details_iteration, previous_di)

    def test_nothing_to_change(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.patch(
            '/auth/credentials/', data={'password': 'testpassword'}, format='json', **headers
        )
        previous_di = self.user.details_iteration
        self.user.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['nothing to change.']}
        self.assertEqual(response.data, expected_data)
        self.assertEqual(self.user.details_iteration, previous_di)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class TestVerification(APITestCase):
    def setUp(self):
        self.user = User(email='test@example.com', name='Test User')
        security.set_password(self.user, 'testpassword')
        self.code = self.user.issue_code('verification')
        self.user.save()
        self.token = security.generate_token(self.user)

    def test_resend_verification_email(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.post('/auth/email-verification/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        previous_verification_code_hash = self.user.verification_code_hash
        previous_verification_code_expires_at = self.user.verification_code_expires_at
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.verification_code_hash, '')
        self.assertNotEqual(self.user.verification_code_hash, previous_verification_code_hash)
        self.assertIsNotNone(self.user.verification_code_expires_at)
        self.assertNotEqual(self.user.verification_code_expires_at, previous_verification_code_expires_at)

    def test_verification_email_limit(self):
        limit = settings.APP_LIMIT_EMAIL_CODES
        for _ in range(limit[0]):
            EmailRecord.objects.create(user=self.user)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.post('/auth/email-verification/', format='json', **headers)
        assert_quota_exceeded(self, response, limit=limit[0], hours=limit[1])
        previous_verification_code_hash = self.user.verification_code_hash
        previous_verification_code_expires_at = self.user.verification_code_expires_at
        self.user.refresh_from_db()
        self.assertEqual(self.user.verification_code_hash, previous_verification_code_hash)
        self.assertEqual(self.user.verification_code_expires_at, previous_verification_code_expires_at)

    def test_complete_verification(self):
        verification_code = self.code
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.put(
            '/auth/email-verification/', data={'code': verification_code}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.user.refresh_from_db()
        self.assertEqual(self.user.verification_code_hash, '')
        self.assertIsNone(self.user.verification_code_expires_at)
        self.assertTrue(self.user.is_verified)

    def test_complete_verification_invalid_code(self):
        invalid_code = 'invalid_code'
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.put(
            '/auth/email-verification/', data={'code': invalid_code}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['invalid email verification code.']}
        self.assertEqual(response.data, expected_data)
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.verification_code_hash, '')
        self.assertIsNotNone(self.user.verification_code_expires_at)

    def test_complete_verification_already_verified(self):
        self.user.email_verified_at = timezone.now()
        self.user.clear_code('verification')
        self.user.save()
        verification_code = 'some_code'
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        response: Response = self.client.put(
            '/auth/email-verification/', data={'code': verification_code}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['email already verified.']}
        self.assertEqual(response.data, expected_data)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class TestPasswordReset(APITestCase):
    def setUp(self):
        self.user = User(email='test@example.com', name='Test User')
        security.set_password(self.user, 'testpassword')
        self.code = self.user.issue_code('reset')
        self.user.save()

    def test_send_password_reset_email(self):
        response: Response = self.client.post(
            '/auth/password-reset/', data={'email': 'test@example.com'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        previous_reset_code_hash = self.user.reset_code_hash
        previous_reset_code_expires_at = self.user.reset_code_expires_at
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.reset_code_hash, '')
        self.assertNotEqual(self.user.reset_code_hash, previous_reset_code_hash)
        self.assertIsNotNone(self.user.reset_code_expires_at)
        self.assertNotEqual(self.user.reset_code_expires_at, previous_reset_code_expires_at)

    def test_password_reset_email_limit(self):
        limit = settings.APP_LIMIT_EMAIL_CODES
        for _ in range(limit[0]):
            EmailRecord.objects.create(user=self.user)
        response: Response = self.client.post(
            '/auth/password-reset/', data={'email': 'test@example.com'}, format='json'
        )
        assert_quota_exceeded(self, response, limit=limit[0], hours=limit[1])
        previous_reset_code_hash = self.user.reset_code_hash
        previous_reset_code_expires_at = self.user.reset_code_expires_at
        self.user.refresh_from_db()
        self.assertEqual(self.user.reset_code_hash, previous_reset_code_hash)
        self.assertEqual(self.user.reset_code_expires_at, previous_reset_code_expires_at)

    def test_verify_password_reset_code(self):
        response: Response = self.client.post(
            '/auth/password-reset/validate/', data={'user': self.user.pk, 'code': self.code}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_verify_invalid_password_reset_code(self):
        invalid_code = 'invalid_code'
        response: Response = self.client.post(
            '/auth/password-reset/validate/', data={'user': self.user.pk, 'code': invalid_code}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['invalid password reset code.']}
        self.assertEqual(response.data, expected_data)

    def test_complete_password_reset(self):
        new_password = 'new$$password'
        previous_di = self.user.details_iteration
        response: Response = self.client.put(
            '/auth/password-reset/',
            data={'user': self.user.pk, 'code': self.code, 'password': new_password},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('token', response.data)
        self.user.refresh_from_db()
        self.assertTrue(security.check_password(self.user, new_password))
        self.assertEqual(self.user.details_iteration, previous_di + 1)
        self.assertEqual(self.user.reset_code_hash, '')
        self.assertIsNone(self.user.reset_code_expires_at)
        self.assertTrue(self.user.is_verified)

    def test_complete_password_reset_keeps_verification_time(self):
        verified_at = timezone.now() - timedelta(days=30)
        self.user.email_verified_at = verified_at
        self.user.save()
        response: Response = self.client.put(
            '/auth/password-reset/',
            data={'user': self.user.pk, 'code': self.code, 'password': 'new$$password'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email_verified_at, verified_at)

    def test_complete_password_reset_invalid_code(self):
        invalid_code = 'invalid_code'
        new_password = 'new$$password'
        previous_password_hash = self.user.password_hash
        previous_di = self.user.details_iteration
        response: Response = self.client.put(
            '/auth/password-reset/',
            data={'user': self.user.pk, 'code': invalid_code, 'password': new_password},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['invalid password reset code.']}
        self.assertEqual(response.data, expected_data)
        self.user.refresh_from_db()
        self.assertEqual(self.user.password_hash, previous_password_hash)
        self.assertEqual(self.user.details_iteration, previous_di)
        self.assertNotEqual(self.user.reset_code_hash, '')
        self.assertIsNotNone(self.user.reset_code_expires_at)

    def test_invalid_user_id(self):
        invalid_user_id = 9999
        verification_code = self.code
        response: Response = self.client.post(
            '/auth/password-reset/validate/', data={'user': invalid_user_id, 'code': verification_code}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        expected_data = {'non_field_errors': ['invalid password reset code.']}
        self.assertEqual(response.data, expected_data)
        response: Response = self.client.put(
            '/auth/password-reset/',
            data={'user': invalid_user_id, 'code': verification_code, 'password': 'new$$password'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, expected_data)


class TestLoginThrottle(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User(email='test@example.com', name='Test User')
        security.set_password(self.user, 'testpassword')
        self.user.save()

    def login(self, email, password='wrongpassword', ip='10.0.0.1'):
        data = {'email': email, 'password': password}
        return self.client.post('/auth/login/', data=data, format='json', REMOTE_ADDR=ip)

    @override_settings(APP_RATE_LOGIN_PER_EMAIL='2/min')
    def test_per_email(self):
        self.assertEqual(self.login('test@example.com').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.login('Test@Example.com', ip='10.0.0.2').status_code, status.HTTP_400_BAD_REQUEST)
        # Even the right password is refused once the address is limited, from any IP.
        response = self.login('test@example.com', password='testpassword', ip='10.0.0.3')
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertTrue(0 < int(response['Retry-After']) <= 60)
        self.assertEqual(self.login('other@example.com').status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(APP_RATE_LOGIN_PER_IP='2/min')
    def test_per_ip(self):
        self.assertEqual(self.login('a@example.com').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.login('b@example.com').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.login('c@example.com').status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(self.login('c@example.com', ip='10.0.0.2').status_code, status.HTTP_400_BAD_REQUEST)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class TestAuthEdgeCases(APITestCase):
    def setUp(self):
        self.user = User(email='test@example.com', name='Test User', email_verified_at=timezone.now())
        security.set_password(self.user, 'testpassword')
        self.user.save()
        self.headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.user)}'}

    def test_resend_when_already_verified(self):
        response = self.client.post('/auth/email-verification/', format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['email already verified.']})
        self.assertEqual(len(mail.outbox), 0)

    def test_unchanged_email_keeps_verification(self):
        data = {'password': 'testpassword', 'email': 'test@example.com', 'new_password': 'new$assword9'}
        response = self.client.patch('/auth/credentials/', data=data, format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_verified)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_change_sends_verification(self):
        data = {'password': 'testpassword', 'email': 'new@example.com'}
        response = self.client.patch('/auth/credentials/', data=data, format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(mail.outbox[0].to, ['new@example.com'])

    def test_email_taken(self):
        User.objects.create(email='taken@example.com', name='Other')
        data = {'password': 'testpassword', 'email': 'taken@example.com'}
        response = self.client.patch('/auth/credentials/', data=data, format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('email', response.data)

    def test_password_reset_unknown_email_sends_nothing(self):
        response = self.client.post('/auth/password-reset/', data={'email': 'nobody@example.com'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset_link_points_to_frontend(self):
        with self.settings(APP_FRONTEND_URL='https://frontend.test'):
            self.client.post('/auth/password-reset/', data={'email': 'test@example.com'}, format='json')
        self.assertIn(f'https://frontend.test/reset-password?user={self.user.pk}&code=', mail.outbox[0].body)


class TestAccountWithoutPassword(APITestCase):
    def test_login_is_refused_not_an_error(self):
        User.objects.create(email='nopassword@example.com', name='No Password')
        response = self.client.post(
            '/auth/login/', {'email': 'nopassword@example.com', 'password': 'anything'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['invalid email or password.']})
