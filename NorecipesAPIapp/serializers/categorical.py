from decimal import Decimal

from rest_framework import serializers

import NorecipesAPIapp.utils.validation as validation
from NorecipesAPIapp.apps import Config
from NorecipesAPIapp.models.categorical import Category, Ingredient, UserIngredient
from NorecipesAPIapp.models.user import User


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ('photo', 'name', 'about')

    def validate_photo(self, value):
        return validation.photo(value)


class CategorySmallData(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ('id', 'photo', 'name')


class CategoryData(serializers.ModelSerializer):
    recipe_count = serializers.IntegerField()
    self_recipe_count = serializers.IntegerField()
    favoured = serializers.SerializerMethodField()

    def __init__(self, *args, user: User, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    class Meta:
        model = Category
        fields = CategorySmallData.Meta.fields + ('about', 'recipe_count', 'self_recipe_count', 'favoured')

    def get_favoured(self, obj: Category):
        if isinstance(self.user, User):
            return obj.favoured_by.filter(pk=self.user.pk).exists()
        return None


class CategoryFilter(serializers.Serializer):
    favoured = serializers.BooleanField(default=False)
    search_string = serializers.CharField(required=False)
    order_by = serializers.ListField(child=serializers.CharField(), required=False)
    order_time_window = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(default=1, min_value=1)
    page_size = serializers.IntegerField(default=20, min_value=1, max_value=100)

    def validate_order_by(self, value):
        return validation.order_by(value, ['name', 'recipe_count', 'self_recipe_count'])


class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ('photo', 'unit', 'name', 'about')

    def validate_photo(self, value):
        return validation.photo(value)


class AmountSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)


class AmountValueSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'))


class IngredientInventorySerializer(serializers.ModelSerializer):
    class Meta:
        model = UserIngredient
        fields = ('amount',)

    def __init__(self, *args, user: User, ingredient: Ingredient, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.ingredient = ingredient

    def validate(self, data):
        data = super().validate(data)
        ingredient_count = UserIngredient.objects.filter(user=self.user).count()
        if Config.ContentLimits.inventory_limit <= ingredient_count:
            raise serializers.ValidationError('inventory limit exceeded.')
        return data

    def create(self, validated_data):
        validated_data['user'] = self.user
        validated_data['ingredient'] = self.ingredient
        return super().create(validated_data)


class IngredientSmallData(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ('id', 'photo', 'unit', 'name')


class IngredientData(IngredientSmallData):
    recipe_count = serializers.IntegerField()
    self_recipe_count = serializers.IntegerField()
    self_amount = serializers.SerializerMethodField()

    def __init__(self, *args, user: User, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    class Meta:
        model = Ingredient
        fields = IngredientSmallData.Meta.fields + ('about', 'recipe_count', 'self_recipe_count', 'self_amount')

    def get_self_amount(self, obj: Ingredient):
        if isinstance(self.user, User):
            try:
                return str(UserIngredient.objects.get(user=self.user, ingredient=obj).amount)
            except UserIngredient.DoesNotExist:
                return None
        return None


class IngredientFilter(serializers.Serializer):
    owned = serializers.BooleanField(default=False)
    used = serializers.BooleanField(default=False)
    search_string = serializers.CharField(required=False)
    order_by = serializers.ListField(child=serializers.CharField(), required=False)
    order_time_window = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(default=1, min_value=1)
    page_size = serializers.IntegerField(default=20, min_value=1, max_value=100)

    def validate_order_by(self, value):
        return validation.order_by(value, ['name', 'recipe_count', 'self_recipe_count'])
