from decimal import Decimal

from django.core.validators import MaxValueValidator, MinLengthValidator, MinValueValidator
from django.db import models

from recipes.models.categorical import Category, Ingredient
from recipes.models.timestamp import EditTimestamped, Timestamped
from recipes.models.user import User


class SubmitStatuses(models.TextChoices):
    UNSUBMITTED = 'UNSUBMITTED', 'Unsubmitted'
    SUBMITTED = 'SUBMITTED', 'Submitted'
    DENIED = 'DENIED', 'Denied'
    ACCEPTED = 'ACCEPTED', 'Accepted'


class Recipe(Timestamped):
    favoured_by = models.ManyToManyField(User, related_name='fav_recipes')
    categories = models.ManyToManyField(Category, related_name='recipes')
    submit_status = models.CharField(max_length=20, choices=SubmitStatuses.choices, default=SubmitStatuses.UNSUBMITTED)
    deny_message = models.CharField(max_length=300, blank=True, default='')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='recipe')
    name = models.CharField(max_length=75, validators=[MinLengthValidator(2)])
    title = models.CharField(max_length=200, validators=[MinLengthValidator(10)])
    prep_time = models.IntegerField(validators=[MinValueValidator(0)])
    calories = models.IntegerField(validators=[MinValueValidator(0)])

    class Meta:
        indexes = [
            models.Index(fields=['submit_status', '-created_at']),
            models.Index(fields=['user', '-created_at']),
        ]

    def __str__(self):
        return self.name

    def mark_edited(self):
        """Any change to the content takes the recipe back to a draft that has to be submitted again."""
        self.submit_status = SubmitStatuses.UNSUBMITTED
        self.deny_message = ''
        self.save(update_fields=['submit_status', 'deny_message'])


class RecipePhoto(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name='recipephoto')
    photo = models.ImageField(upload_to='recipe/')
    number = models.IntegerField(default=1, validators=[MinValueValidator(1)])

    def __str__(self):
        return f'Recipe {self.recipe_id} photo {self.number}'


class RecipeInstruction(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name='recipeinstruction')
    photo = models.ImageField(upload_to='instruction/', null=True, blank=True)
    number = models.IntegerField(default=1, validators=[MinValueValidator(1)])
    title = models.CharField(max_length=100, validators=[MinLengthValidator(5)])
    content = models.CharField(max_length=2000, validators=[MinLengthValidator(25)])

    def __str__(self):
        return f'Recipe {self.recipe_id} step {self.number}: {self.title}'


class RecipeIngredient(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name='recipeingredient')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name='recipeingredient')
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        unique_together = ('recipe', 'ingredient')

    def __str__(self):
        return f'Recipe {self.recipe_id}: {self.amount} x {self.ingredient_id}'


class Rating(EditTimestamped):
    liked_by = models.ManyToManyField(User, related_name='liked_ratings')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='rating')
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name='rating')
    photo = models.ImageField(upload_to='rating/', null=True, blank=True)
    stars = models.IntegerField(validators=[MinValueValidator(0), MaxValueValidator(5)])
    content = models.CharField(max_length=500, blank=True, default='', validators=[MinLengthValidator(10)])

    class Meta:
        unique_together = ('user', 'recipe')
        indexes = [
            models.Index(fields=['recipe', '-created_at']),
            models.Index(fields=['user', '-created_at']),
        ]

    def __str__(self):
        return f'{self.stars}* by {self.user_id} on recipe {self.recipe_id}'
