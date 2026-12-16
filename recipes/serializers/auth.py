from django.contrib.auth import password_validation
from django.contrib.auth.hashers import PBKDF2PasswordHasher, make_password
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

import recipes.utils.security as security
from recipes.models.user import User

# Checked against when the email is unknown, so a login takes as long for missing accounts as for real ones.
_DUMMY_PASSWORD_HASH = make_password('dummy-password')


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})

    def validate(self, attrs):
        user = User.objects.filter(email=attrs['email']).first()
        if user is None:
            PBKDF2PasswordHasher().verify(attrs['password'], _DUMMY_PASSWORD_HASH)
            raise serializers.ValidationError('invalid email or password.')
        if not security.check_password(user, attrs['password']):
            raise serializers.ValidationError('invalid email or password.')
        attrs['user'] = user
        return attrs


class CredentialsSerializer(serializers.Serializer):
    """Changes email and/or password; the current password is required either way."""

    password = serializers.CharField(write_only=True, style={'input_type': 'password'})
    email = serializers.EmailField(required=False, validators=[UniqueValidator(queryset=User.objects.all())])
    new_password = serializers.CharField(required=False, write_only=True, style={'input_type': 'password'})

    def validate_password(self, value):
        if not security.check_password(self.instance, value):
            raise serializers.ValidationError('invalid password.')
        return value

    def validate_new_password(self, value):
        password_validation.validate_password(value)
        return value

    def validate(self, attrs):
        if attrs.get('email') == self.instance.email:
            attrs.pop('email')  # unchanged, so nothing to re-verify
        if 'email' not in attrs and 'new_password' not in attrs:
            raise serializers.ValidationError('nothing to change.')
        return attrs

    def update(self, user: User, validated_data):
        if 'new_password' in validated_data:
            security.set_password(user, validated_data['new_password'])
        if 'email' in validated_data:
            user.email = validated_data['email']
            user.email_verified_at = None
        user.details_iteration += 1  # revokes every token issued before the change
        user.save()
        return user


class EmailVerificationSerializer(serializers.Serializer):
    code = serializers.CharField()

    def validate(self, attrs):
        user: User = self.context['request'].user
        if user.is_verified:
            raise serializers.ValidationError('email already verified.')
        if not user.check_code('verification', attrs['code']):
            raise serializers.ValidationError('invalid email verification code.')
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetCodeSerializer(serializers.Serializer):
    """user and code as given in the emailed reset link."""

    user = serializers.IntegerField()
    code = serializers.CharField()

    def validate(self, attrs):
        user = User.objects.filter(pk=attrs['user'], banned=False).first()
        if user is None or not user.check_code('reset', attrs['code']):
            raise serializers.ValidationError('invalid password reset code.')
        attrs['user'] = user
        return attrs


class PasswordResetSerializer(PasswordResetCodeSerializer):
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value
