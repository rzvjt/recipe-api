from django.conf import settings
from django.db.models import DecimalField, F, Min, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce, Floor
from rest_framework import serializers

import recipes.queries as queries
import recipes.serializers.categorical as categorical_serializers
import recipes.serializers.user as user_serializers
import recipes.utils.validation as validation
from recipes.models.categorical import UserIngredient
from recipes.models.recipe import Recipe, RecipeIngredient, RecipeInstruction, RecipePhoto
from recipes.models.user import User


def _requesting_user(serializer):
    request = serializer.context.get('request')
    user = request.user if request else None
    return user if isinstance(user, User) else None


class RecipeWriteSerializer(serializers.ModelSerializer):
    """The recipe's own fields; photos, instructions and ingredients have their own endpoints."""

    class Meta:
        model = Recipe
        fields = ('categories', 'name', 'title', 'prep_time', 'calories')

    def validate_categories(self, value):
        if len(value) > settings.APP_MAX_RECIPE_CATEGORIES:
            raise serializers.ValidationError('category limit exceeded.')
        return value

    def update(self, instance: Recipe, validated_data):
        instance = super().update(instance, validated_data)
        instance.mark_edited()
        return instance


class RecipeListSerializer(serializers.ModelSerializer):
    """Reads a queryset annotated with queries.recipe_stats and select_related('user')."""

    photo = serializers.SerializerMethodField()
    user = user_serializers.UserSmallData(read_only=True)
    deny_message = serializers.SerializerMethodField()
    rating_count = serializers.IntegerField(read_only=True)
    avg_rating = serializers.FloatField(read_only=True, allow_null=True)
    favoured = serializers.BooleanField(read_only=True, allow_null=True)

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
            'submit_status',
            'deny_message',
            'rating_count',
            'avg_rating',
            'favoured',
        )

    def get_photo(self, obj: Recipe):
        """The first photo, from the `cover` annotation (a file name), as the URL an ImageField would give."""
        if not obj.cover:
            return None
        url = RecipePhoto._meta.get_field('photo').storage.url(obj.cover)
        request = self.context.get('request')
        return request.build_absolute_uri(url) if request else url

    def get_deny_message(self, obj: Recipe):
        user = _requesting_user(self)
        return obj.deny_message if user and obj.user_id == user.pk else None


class RecipePhotoData(serializers.ModelSerializer):
    class Meta:
        model = RecipePhoto
        fields = ('id', 'number', 'photo')


class RecipeInstructionData(serializers.ModelSerializer):
    class Meta:
        model = RecipeInstruction
        fields = ('id', 'number', 'photo', 'title', 'content')


class RecipeIngredientData(serializers.ModelSerializer):
    ingredient = categorical_serializers.IngredientSmallData(read_only=True)

    class Meta:
        model = RecipeIngredient
        fields = ('ingredient', 'amount')


class RecipeDetailSerializer(RecipeListSerializer):
    """Also needs queries.recipe_detail_stats and the prefetches in RecipeViewSet.get_queryset."""

    favoured_count = serializers.IntegerField(read_only=True)
    cookable_portions = serializers.SerializerMethodField()
    categories = categorical_serializers.CategorySmallData(many=True, read_only=True)
    ingredients = RecipeIngredientData(source='recipeingredient', many=True, read_only=True)
    photos = RecipePhotoData(source='recipephoto', many=True, read_only=True)
    instructions = RecipeInstructionData(source='recipeinstruction', many=True, read_only=True)

    class Meta:
        model = Recipe
        fields = RecipeListSerializer.Meta.fields + (
            'cookable_portions',
            'favoured_count',
            'categories',
            'ingredients',
            'photos',
            'instructions',
        )

    def get_cookable_portions(self, obj: Recipe):
        """How many times the user could cook it from their inventory; null when anonymous or no ingredients."""
        user = _requesting_user(self)
        if user is None:
            return None
        owned = UserIngredient.objects.filter(user=user, ingredient=OuterRef('ingredient')).values('amount')[:1]
        portions = Floor(Coalesce(Subquery(owned), Value(0), output_field=DecimalField()) / F('amount'))
        result = RecipeIngredient.objects.filter(recipe=obj).aggregate(portions=Min(portions))['portions']
        return int(result) if result is not None else None


class NumberedPartSerializer(serializers.ModelSerializer):
    """
    A recipe photo or instruction: an ordered list per recipe, numbered from 1. Inserting or moving one shifts
    the others in one UPDATE each; out-of-range numbers are clamped, and a missing number appends. Saved with
    context['recipe'].
    """

    limit_setting: str
    limit_error: str

    def siblings(self, recipe: Recipe):
        return self.Meta.model.objects.filter(recipe=recipe)

    def validate_photo(self, value):
        return validation.photo(value)

    def validate(self, attrs):
        recipe = self.context['recipe']
        if self.instance is None and self.siblings(recipe).count() >= getattr(settings, self.limit_setting):
            raise serializers.ValidationError(self.limit_error)
        return attrs

    def create(self, validated_data):
        recipe = self.context['recipe']
        count = self.siblings(recipe).count()
        number = min(validated_data.get('number', count + 1), count + 1)
        self.siblings(recipe).filter(number__gte=number).update(number=F('number') + 1)
        instance = super().create({**validated_data, 'recipe': recipe, 'number': number})
        recipe.mark_edited()
        return instance

    def update(self, instance, validated_data):
        if 'number' in validated_data:
            siblings = self.siblings(instance.recipe)
            old, new = instance.number, min(validated_data['number'], siblings.count())
            if new > old:
                siblings.filter(number__gt=old, number__lte=new).update(number=F('number') - 1)
            elif new < old:
                siblings.filter(number__gte=new, number__lt=old).update(number=F('number') + 1)
            validated_data['number'] = new
        instance = super().update(instance, validated_data)
        instance.recipe.mark_edited()
        return instance

    @classmethod
    def delete(cls, instance):
        cls.Meta.model.objects.filter(recipe=instance.recipe, number__gt=instance.number).update(number=F('number') - 1)
        instance.delete()
        instance.recipe.mark_edited()


class RecipePhotoSerializer(NumberedPartSerializer):
    limit_setting = 'APP_MAX_RECIPE_PHOTOS'
    limit_error = 'photo limit exceeded.'

    class Meta:
        model = RecipePhoto
        fields = ('id', 'number', 'photo')
        extra_kwargs = {'number': {'required': False}}


class RecipeInstructionSerializer(NumberedPartSerializer):
    limit_setting = 'APP_MAX_RECIPE_INSTRUCTIONS'
    limit_error = 'instruction limit exceeded.'

    class Meta:
        model = RecipeInstruction
        fields = ('id', 'number', 'photo', 'title', 'content')
        extra_kwargs = {'number': {'required': False}}


class RecipeIngredientSerializer(serializers.ModelSerializer):
    """Sets how much of an ingredient the recipe needs; saved with save(recipe=..., ingredient=...)."""

    ingredient = categorical_serializers.IngredientSmallData(read_only=True)

    class Meta:
        model = RecipeIngredient
        fields = ('ingredient', 'amount')

    def validate(self, attrs):
        recipe = self.context['recipe']
        count = RecipeIngredient.objects.filter(recipe=recipe).count()
        if self.instance is None and count >= settings.APP_MAX_RECIPE_INGREDIENTS:
            raise serializers.ValidationError('ingredient limit exceeded.')
        return attrs


class RecipeSubmitSerializer(serializers.Serializer):
    """Checks context['recipe'] is complete enough to be reviewed."""

    def validate(self, attrs):
        recipe: Recipe = self.context['recipe']
        for parts, name in (
            (recipe.categories, 'categories'),
            (recipe.recipephoto, 'photos'),
            (recipe.recipeinstruction, 'instructions'),
            (recipe.recipeingredient, 'ingredients'),
        ):
            if not parts.exists():
                raise serializers.ValidationError(f"{name} can't be empty.")
        return attrs


class RecipeDenySerializer(serializers.ModelSerializer):
    class Meta:
        model = Recipe
        fields = ('deny_message',)


class RecipeCookSerializer(serializers.Serializer):
    """Checks the user's inventory covers context['recipe'] for the given servings."""

    servings = serializers.IntegerField(default=1, min_value=1)

    def validate(self, attrs):
        if queries.missing_ingredients(
            self.context['recipe'], self.context['request'].user, attrs['servings']
        ).exists():
            raise serializers.ValidationError('insufficient ingredients.')
        return attrs
