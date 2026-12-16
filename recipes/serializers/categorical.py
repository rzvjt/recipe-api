from decimal import Decimal

from django.conf import settings
from rest_framework import serializers

import recipes.utils.validation as validation
from recipes.models.categorical import Category, Ingredient, UserIngredient


class CategorySmallData(serializers.ModelSerializer):
    """Category summary nested in recipes."""

    class Meta:
        model = Category
        fields = ('id', 'photo', 'name')


class CategorySerializer(serializers.ModelSerializer):
    """Reads come from a queryset annotated with queries.category_stats; writes take photo, name, about."""

    recipe_count = serializers.IntegerField(read_only=True)
    self_recipe_count = serializers.IntegerField(read_only=True)
    favoured = serializers.BooleanField(read_only=True, allow_null=True)

    class Meta:
        model = Category
        fields = ('id', 'photo', 'name', 'about', 'recipe_count', 'self_recipe_count', 'favoured')

    def validate_photo(self, value):
        return validation.photo(value)


class IngredientSmallData(serializers.ModelSerializer):
    """Ingredient summary nested in recipes and the inventory."""

    class Meta:
        model = Ingredient
        fields = ('id', 'photo', 'unit', 'name')


class IngredientSerializer(serializers.ModelSerializer):
    """Reads come from a queryset annotated with queries.ingredient_stats; writes take photo, unit, name, about."""

    recipe_count = serializers.IntegerField(read_only=True)
    self_recipe_count = serializers.IntegerField(read_only=True)
    self_amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True, allow_null=True)

    class Meta:
        model = Ingredient
        fields = ('id', 'photo', 'unit', 'name', 'about', 'recipe_count', 'self_recipe_count', 'self_amount')

    def validate_photo(self, value):
        return validation.photo(value)


class InventorySerializer(serializers.ModelSerializer):
    """An inventory entry; saved with save(user=..., ingredient=...)."""

    ingredient = IngredientSmallData(read_only=True)

    class Meta:
        model = UserIngredient
        fields = ('ingredient', 'amount')

    def validate(self, attrs):
        user = self.context['request'].user
        if (
            self.instance is None
            and UserIngredient.objects.filter(user=user).count() >= settings.APP_MAX_INVENTORY_ITEMS
        ):
            raise serializers.ValidationError('inventory limit exceeded.')
        return attrs


# Used by the recipe ingredient view until 4.6.
class AmountSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)


class AmountValueSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'))
