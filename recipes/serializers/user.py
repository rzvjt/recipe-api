from django.contrib.auth import password_validation
from rest_framework import serializers

import recipes.utils.security as security
import recipes.utils.validation as validation
import recipes.utils.verification as verification
from recipes.models.user import User, UserReport


class UserSmallData(serializers.ModelSerializer):
    """Author summary nested in recipes and ratings."""

    class Meta:
        model = User
        fields = ('id', 'photo', 'name', 'created_at')


class UserSerializer(serializers.ModelSerializer):
    """Public profile. The stats are annotations from recipes.queries.user_stats."""

    recipe_count = serializers.IntegerField(read_only=True)
    rating_count = serializers.IntegerField(read_only=True)
    avg_rating = serializers.FloatField(read_only=True, allow_null=True)

    class Meta:
        model = User
        fields = ('id', 'photo', 'name', 'about', 'created_at', 'recipe_count', 'rating_count', 'avg_rating')


class UserStaffSerializer(UserSerializer):
    """What admins and moderators see."""

    report_count = serializers.IntegerField(read_only=True)

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ('email', 'moderator', 'report_count')


class UserMeSerializer(UserSerializer):
    verified = serializers.BooleanField(source='is_verified', read_only=True)

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ('email', 'moderator', 'verified')


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})

    class Meta:
        model = User
        fields = ('photo', 'email', 'name', 'about', 'password')

    def validate_photo(self, value):
        return validation.photo(value)

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    def create(self, validated_data):
        password = validated_data.pop('password')
        user = User(**validated_data)
        security.set_password(user, password)
        user.save()
        verification.Email.send(user)
        return user


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('photo', 'name', 'about')

    def validate_photo(self, value):
        return validation.photo(value)


class ReportSerializer(serializers.Serializer):
    """Reports context['reported'] on behalf of the requesting user."""

    def validate(self, attrs):
        user, reported = self.context['request'].user, self.context['reported']
        if reported == user:
            raise serializers.ValidationError('you cannot report yourself.')
        if UserReport.objects.filter(user=user, reported=reported).exists():
            raise serializers.ValidationError('user already reported.')
        return attrs

    def create(self, validated_data):
        return UserReport.objects.create(user=self.context['request'].user, reported=self.context['reported'])
