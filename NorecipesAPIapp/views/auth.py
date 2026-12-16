import logging
from datetime import timedelta

from django.db import transaction
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

import NorecipesAPIapp.serializers.auth as serializers
import NorecipesAPIapp.utils.permission as permission
import NorecipesAPIapp.utils.security as security
import NorecipesAPIapp.utils.validation as validation
import NorecipesAPIapp.utils.verification as verification
from NorecipesAPIapp.apps import Config
from NorecipesAPIapp.models.timestamp import utc_now
from NorecipesAPIapp.models.user import EmailRecord, User
from NorecipesAPIapp.utils.exception import ContentLimitException

log = logging.getLogger(__name__)


class TokenView(APIView):
    @transaction.atomic
    def post(self, request: Request):
        user: User = permission.user(request)
        user.refresh_from_db()
        token = security.generate_token(user)
        return Response({'token': token}, status=status.HTTP_200_OK)


class LoginView(APIView):
    @transaction.atomic
    def post(self, request: Request):
        serializer = serializers.LoginSerializer(data=request.data)
        serializer = validation.serializer(serializer)
        user = User.objects.get(email=serializer.validated_data['email'])
        token = security.generate_token(user)
        log.info(f'User logged in - user {user.pk}')
        return Response({'token': token}, status=status.HTTP_200_OK)


class UpdateView(APIView):
    @transaction.atomic
    def put(self, request: Request):
        user: User = permission.user(request)
        user.refresh_from_db()
        serializer = serializers.UpdateSerializer(instance=user, data=request.data, partial=True)
        validation.serializer(serializer).save()
        token = security.generate_token(user)
        log.info(f'User auth updated - user {user.pk}')
        return Response({'token': token}, status=status.HTTP_200_OK)


class VerificationView(APIView):
    @transaction.atomic
    def post(self, request: Request):
        user: User = permission.user(request)
        user.refresh_from_db()
        limit = Config.ContentLimits.email_code
        dtm_offset = utc_now() - timedelta(hours=limit[1])
        EmailRecord.objects.filter(created_at__lte=dtm_offset).delete()
        if validation.is_limited(user, EmailRecord, limit):
            raise ContentLimitException({'limit': limit[0], 'hours': limit[1]})
        validation.serializer(serializers.SendVerificationSerializer(user=user, data={}))
        verification.Email.send(user)
        log.info(f'Verification email sent - user {user.pk}')
        return Response({}, status=status.HTTP_200_OK)

    @transaction.atomic
    def put(self, request: Request, code: str):
        user: User = permission.user(request)
        user.refresh_from_db()
        serializer = serializers.CompleteVerificationSerializer(user=user, code=code, data={})
        validation.serializer(serializer)
        user.vcode = user.vcode_expiry = None
        user.save()
        log.info(f'Email verified - user {user.pk}')
        return Response({}, status=status.HTTP_200_OK)


class PasswordResetView(APIView):
    @transaction.atomic
    def post(self, request: Request):
        serializer = serializers.SendPasswordResetSerializer(data=request.data)
        serializer = validation.serializer(serializer)
        user: User = serializer.validated_data['user']
        if isinstance(user, User):
            limit = Config.ContentLimits.email_code
            dtm_offset = utc_now() - timedelta(hours=limit[1])
            EmailRecord.objects.filter(created_at__lte=dtm_offset).delete()
            if validation.is_limited(user, EmailRecord, Config.ContentLimits.email_code):
                raise ContentLimitException({'limit': limit[0], 'hours': limit[1]})
            verification.PasswordReset.send(user)
            log.info(f'Password reset email sent - user {user.pk}')
        return Response({}, status=status.HTTP_200_OK)

    def get(self, _: Request, user_id: int, code: str):
        serializer = serializers.CheckPasswordResetSerializer(user_id=user_id, code=code, data={})
        validation.serializer(serializer)
        return Response({}, status=status.HTTP_200_OK)

    @transaction.atomic
    def put(self, request: Request, user_id: int, code: str):
        serializer = serializers.CompletePasswordResetSerializer(data=request.data, user_id=user_id, code=code)
        serializer = validation.serializer(serializer)
        user: User = serializer.validated_data['user']
        user.pcode = user.pcode_expiry = user.vcode = user.vcode_expiry = None
        security.set_password(user, serializer.validated_data['password'])
        user.details_iteration += 1
        user.save()
        token = security.generate_token(user)
        log.info(f'Password reset - user {user_id}')
        return Response({'token': token}, status=status.HTTP_200_OK)
