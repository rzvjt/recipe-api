from django.utils import timezone
from rest_framework import serializers

import recipes.serializers.user as user_serializers
import recipes.utils.validation as validation
from recipes.models.recipe import Rating, Recipe, RecipePhoto
from recipes.models.recipe import SubmitStatuses as Statuses
from recipes.models.user import User


class RecipeSmallData(serializers.ModelSerializer):
    photo = serializers.SerializerMethodField()
    user = user_serializers.UserSmallData()

    class Meta:
        model = Recipe
        fields = (
            'id',
            'photo',
            'user',
            'name',
            'title',
            'prep_time',
            'calories',
            'created_at',
        )

    def get_photo(self, obj: Recipe):
        recipe_photo = RecipePhoto.objects.filter(recipe=obj).order_by('number').first()
        return recipe_photo.photo.url if recipe_photo is not None else None


class RatingCreateSerializer(serializers.ModelSerializer):
    recipe = serializers.PrimaryKeyRelatedField(queryset=Recipe.objects.filter(submit_status=Statuses.ACCEPTED))

    class Meta:
        model = Rating
        fields = ('recipe', 'photo', 'stars', 'content')

    def __init__(self, *args, user: User, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def validate_photo(self, value):
        return validation.photo(value)

    def validate(self, data):
        data = super().validate(data)
        if Rating.objects.filter(user=self.user, recipe=data['recipe']).exists():
            raise serializers.ValidationError('recipe already rated.')
        return data

    def create(self, validated_data: dict):
        validated_data['user'] = self.user
        return super().create(validated_data)


class RatingUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Rating
        fields = ('photo', 'stars', 'content')

    def validate_photo(self, value):
        return validation.photo(value)

    def update(self, instance: Rating, validated_data):
        instance.edited_at = timezone.now()
        return super().update(instance, validated_data)


class RatingAbstractData(serializers.ModelSerializer):
    liked = serializers.SerializerMethodField()
    like_count = serializers.IntegerField()

    def __init__(self, *args, user: User, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    class Meta:
        model = Rating
        fields = ('id', 'photo', 'stars', 'content', 'created_at', 'edited_at', 'like_count', 'liked')

    def get_liked(self, obj: Rating):
        if isinstance(self.user, User):
            return obj.liked_by.filter(pk=self.user.pk).exists()
        return None


class RatingRecipeData(RatingAbstractData):
    user = user_serializers.UserSmallData()

    class Meta:
        model = Rating
        fields = RatingAbstractData.Meta.fields + ('user',)


class RatingUserData(RatingAbstractData):
    recipe = RecipeSmallData()

    class Meta:
        model = Rating
        fields = RatingAbstractData.Meta.fields + ('recipe',)


class RatingData(RatingAbstractData):
    user = user_serializers.UserSmallData()
    recipe = RecipeSmallData()

    class Meta:
        model = Rating
        fields = RatingAbstractData.Meta.fields + ('user', 'recipe')


class RatingFilter(serializers.Serializer):
    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(banned=False), required=False)
    recipe = serializers.PrimaryKeyRelatedField(
        queryset=Recipe.objects.filter(submit_status=Statuses.ACCEPTED), required=False
    )
    liked = serializers.BooleanField(default=False)
    has_content = serializers.BooleanField(default=True)
    search_string = serializers.CharField(required=False)
    order_by = serializers.ListField(child=serializers.CharField(), required=False)
    page = serializers.IntegerField(default=1, min_value=1)
    page_size = serializers.IntegerField(default=20, min_value=1, max_value=100)

    def validate_order_by(self, value):
        return validation.order_by(value, ['like_count', 'created_at', 'stars'])
