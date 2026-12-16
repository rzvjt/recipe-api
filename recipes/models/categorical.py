from decimal import Decimal

from django.core.validators import MinLengthValidator, MinValueValidator
from django.db import models

from recipes.models.user import User


class Category(models.Model):
    favoured_by = models.ManyToManyField(User, related_name='fav_categories')
    photo = models.ImageField(upload_to='category/')
    name = models.CharField(max_length=75, unique=True, validators=[MinLengthValidator(2)])
    about = models.CharField(max_length=200, blank=True, default='')

    def __str__(self):
        return self.name


class IngredientUnits(models.TextChoices):
    GRAM = 'g', 'Gram'
    KILOGRAM = 'kg', 'Kilogram'
    MILLILITER = 'ml', 'Milliliter'
    LITER = 'l', 'Liter'
    TEASPOON = 'tsp', 'Teaspoon'
    TABLESPOON = 'tbsp', 'Tablespoon'
    CUP = 'cup', 'Cup'
    PIECE = 'pcs', 'Piece'
    PINCH = 'pinch', 'Pinch'


class Ingredient(models.Model):
    photo = models.ImageField(upload_to='ingredient/')
    name = models.CharField(max_length=75, unique=True, validators=[MinLengthValidator(2)])
    unit = models.CharField(max_length=10, choices=IngredientUnits.choices)
    about = models.CharField(max_length=200, blank=True, default='')

    def __str__(self):
        return f'{self.name} ({self.unit})'


class UserIngredient(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='useringredient')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name='useringredient')
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        unique_together = ('user', 'ingredient')

    def __str__(self):
        return f'{self.user_id}: {self.amount} x {self.ingredient_id}'
