from django.utils import timezone
from rest_framework import serializers

import recipes.serializers.user as user_serializers
import recipes.utils.validation as validation
from recipes.models.recipe import Rating, Recipe, SubmitStatuses


class RecipeSummarySerializer(serializers.ModelSerializer):
    """The rated recipe; `photo` is the first of its photos, prefetched in order as `recipephoto`."""

    photo = serializers.SerializerMethodField()
    user = user_serializers.UserSmallData(read_only=True)

    class Meta:
        model = Recipe
        fields = ('id', 'photo', 'user', 'name', 'title', 'prep_time', 'calories', 'created_at')

    def get_photo(self, obj: Recipe):
        photos = obj.recipephoto.all()
        if not photos:
            return None
        request = self.context.get('request')
        url = photos[0].photo.url
        return request.build_absolute_uri(url) if request else url


class RatingSerializer(serializers.ModelSerializer):
    """
    Reads a queryset annotated with queries.rating_stats. Writes take recipe (only on create), stars, content
    and photo; saved with save(user=...).
    """

    recipe = serializers.PrimaryKeyRelatedField(
        queryset=Recipe.objects.filter(submit_status=SubmitStatuses.ACCEPTED), write_only=True
    )
    user = user_serializers.UserSmallData(read_only=True)
    like_count = serializers.IntegerField(read_only=True)
    liked = serializers.BooleanField(read_only=True, allow_null=True)

    class Meta:
        model = Rating
        fields = (
            'id',
            'recipe',
            'photo',
            'stars',
            'content',
            'created_at',
            'edited_at',
            'like_count',
            'liked',
            'user',
        )
        read_only_fields = ('created_at', 'edited_at')

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['recipe'] = RecipeSummarySerializer(instance.recipe, context=self.context).data
        return data

    def validate_photo(self, value):
        return validation.photo(value)

    def validate(self, attrs):
        user = self.context['request'].user
        if self.instance is None and Rating.objects.filter(user=user, recipe=attrs['recipe']).exists():
            raise serializers.ValidationError('recipe already rated.')
        return attrs


class RatingEditSerializer(RatingSerializer):
    """PATCH: a rating stays on its recipe."""

    recipe = None

    class Meta(RatingSerializer.Meta):
        fields = tuple(field for field in RatingSerializer.Meta.fields if field != 'recipe')

    def update(self, instance: Rating, validated_data):
        validated_data['edited_at'] = timezone.now()
        return super().update(instance, validated_data)
