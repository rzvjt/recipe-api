import logging

from django.db import transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

import recipes.serializers.auth as serializers
import recipes.utils.security as security
import recipes.utils.verification as verification
from recipes.models.user import User
from recipes.permissions import IsUser
from recipes.throttling import EmailCodeQuota, LoginPerEmailThrottle, LoginPerIPThrottle
from recipes.views.base import ActionConfigMixin

log = logging.getLogger(__name__)


def token_response(user: User, status_code=status.HTTP_200_OK):
    return Response({'token': security.generate_token(user)}, status=status_code)


class AuthViewSet(ActionConfigMixin, viewsets.GenericViewSet):
    """
    POST  /auth/login/                     email + password -> token
    POST  /auth/token/                     fresh token for the current user
    PATCH /auth/credentials/               change email and/or password (revokes older tokens) -> token
    POST  /auth/email-verification/        resend the verification email
    PUT   /auth/email-verification/        confirm with the emailed code
    POST  /auth/password-reset/            email a reset link (always 204, so emails can't be probed)
    POST  /auth/password-reset/validate/   check a reset link's user + code
    PUT   /auth/password-reset/            set a new password with user + code -> token
    """

    permission_classes = [AllowAny]
    permission_classes_by_action = {
        'token': [IsUser],
        'credentials': [IsUser],
        'email_verification': [IsUser],
        'confirm_email_verification': [IsUser],
    }
    throttle_classes = []
    throttle_classes_by_action = {
        'login': [LoginPerIPThrottle, LoginPerEmailThrottle],
        'email_verification': [EmailCodeQuota],
        'password_reset': [EmailCodeQuota],
    }

    @action(detail=False, methods=['post'])
    def login(self, request):
        serializer = serializers.LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data['user']
        log.info('User logged in - user %s', user.pk)
        return token_response(user)

    @action(detail=False, methods=['post'])
    def token(self, request):
        return token_response(request.user)

    @action(detail=False, methods=['patch'])
    @transaction.atomic
    def credentials(self, request):
        serializer = serializers.CredentialsSerializer(request.user, data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        if 'email' in serializer.validated_data:
            verification.send_verification_email(user)
        log.info('User auth updated - user %s', user.pk)
        return token_response(user)

    @action(detail=False, methods=['post'], url_path='email-verification')
    @transaction.atomic
    def email_verification(self, request):
        user: User = request.user
        if user.is_verified:
            return Response({'non_field_errors': ['email already verified.']}, status=status.HTTP_400_BAD_REQUEST)
        verification.send_verification_email(user)
        log.info('Verification email sent - user %s', user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @email_verification.mapping.put
    @transaction.atomic
    def confirm_email_verification(self, request):
        serializer = serializers.EmailVerificationSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user: User = request.user
        user.email_verified_at = timezone.now()
        user.clear_code('verification')
        user.save()
        log.info('Email verified - user %s', user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['post'], url_path='password-reset')
    @transaction.atomic
    def password_reset(self, request):
        serializer = serializers.PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(email=serializer.validated_data['email'], banned=False).first()
        if user is not None:
            verification.send_password_reset_email(user)
            log.info('Password reset email sent - user %s', user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['post'], url_path='password-reset/validate')
    def validate_password_reset(self, request):
        serializers.PasswordResetCodeSerializer(data=request.data).is_valid(raise_exception=True)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @password_reset.mapping.put
    @transaction.atomic
    def complete_password_reset(self, request):
        serializer = serializers.PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user: User = serializer.validated_data['user']
        security.set_password(user, serializer.validated_data['password'])
        user.clear_code('reset')
        user.clear_code('verification')
        # The reset link proves the user controls the inbox, so it also verifies the email.
        if not user.is_verified:
            user.email_verified_at = timezone.now()
        user.details_iteration += 1
        user.save()
        log.info('Password reset - user %s', user.pk)
        return token_response(user)
