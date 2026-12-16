from datetime import timedelta
from decimal import Decimal

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APITestCase

import recipes.tests.media_utils as media_utils
import recipes.utils.security as security
from recipes.models.categorical import Category, Ingredient, UserIngredient
from recipes.models.recipe import (
    Rating,
    Recipe,
    RecipeIngredient,
    RecipeInstruction,
    RecipePhoto,
    SubmitStatuses,
)
from recipes.models.user import User
from recipes.tests.helpers import api_datetime, api_url, assert_quota_exceeded


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRecipeCUD(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.moderator = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator)
        self.category1 = Category.objects.create(name='Category 1', photo=media_utils.generate_test_image())
        self.category2 = Category.objects.create(name='Category 2', photo=media_utils.generate_test_image())

    def tearDown(self):
        media_utils.delete_test_media()

    def test_create_recipe(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            '/recipes/',
            data={
                'name': 'New Recipe',
                'title': 'New Recipe Title',
                'categories': [self.category1.pk],
                'prep_time': 30,
                'calories': 200,
            },
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('id', response.data)
        new_recipe = Recipe.objects.get(pk=response.data['id'])
        self.assertEqual(new_recipe.name, 'New Recipe')
        self.assertEqual(new_recipe.title, 'New Recipe Title')
        self.assertEqual(new_recipe.prep_time, 30)
        self.assertEqual(new_recipe.calories, 200)
        self.assertEqual(new_recipe.user, self.user)
        self.assertIn(self.category1, new_recipe.categories.all())

    @override_settings(APP_MAX_RECIPE_CATEGORIES=1)
    def test_create_recipe_category_limit_exceeded(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        categories = [self.category1.pk, self.category2.pk]
        response: Response = self.client.post(
            '/recipes/',
            data={
                'name': 'Some Recipe',
                'title': 'Recipe with too many categories',
                'categories': categories,
                'prep_time': 30,
                'calories': 200,
            },
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'categories': ['category limit exceeded.']})

    @override_settings(APP_LIMIT_RECIPES=(1, 24))
    def test_create_recipe_limit_exceeded_for_regular_user(self):
        Recipe.objects.create(
            user=self.user, name='Existing Recipe', title='Existing Recipe Title', prep_time=30, calories=200
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            '/recipes/',
            data={
                'name': 'New Recipe',
                'title': 'New Recipe Title',
                'categories': [self.category1.pk],
                'prep_time': 30,
                'calories': 200,
            },
            format='json',
            **headers,
        )
        assert_quota_exceeded(self, response, limit=1, hours=24)

    @override_settings(APP_LIMIT_RECIPES_MODERATOR=(1, 24))
    def test_create_recipe_limit_exceeded_for_moderator(self):
        Recipe.objects.create(
            user=self.moderator, name='Existing Recipe', title='Existing Recipe Title', prep_time=30, calories=200
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(
            '/recipes/',
            data={
                'name': 'New Recipe',
                'title': 'New Recipe Title',
                'categories': [self.category1.pk],
                'prep_time': 30,
                'calories': 200,
            },
            format='json',
            **headers,
        )
        assert_quota_exceeded(self, response, limit=1, hours=24)

    def test_update_recipe(self):
        recipe = Recipe.objects.create(
            user=self.user, name='Original Recipe', title='Original Recipe Title', prep_time=30, calories=200
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.patch(
            f'/recipes/{recipe.pk}/',
            data={'name': 'Updated Recipe', 'title': 'Updated Recipe Title', 'prep_time': 45, 'calories': 300},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        recipe.refresh_from_db()
        self.assertEqual(recipe.name, 'Updated Recipe')
        self.assertEqual(recipe.title, 'Updated Recipe Title')
        self.assertEqual(recipe.prep_time, 45)
        self.assertEqual(recipe.calories, 300)

    def test_update_recipe_unauthorized(self):
        recipe = Recipe.objects.create(
            user=self.user, name='Original Recipe', title='Original Recipe Title', prep_time=30, calories=200
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.patch(
            f'/recipes/{recipe.pk}/',
            data={
                'name': 'Unauthorized Update',
                'title': 'This should fail',
            },
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        recipe.refresh_from_db()
        self.assertNotEqual(recipe.name, 'Unauthorized Update')
        self.assertNotEqual(recipe.title, 'This should fail')

    def test_delete_recipe(self):
        recipe = Recipe.objects.create(
            user=self.user, name='Recipe to delete', title='Recipe to delete Title', prep_time=30, calories=200
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(f'/recipes/{recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Recipe.objects.filter(pk=recipe.pk).exists())

    def test_delete_recipe_unauthorized(self):
        recipe = Recipe.objects.create(
            user=self.user, name='Recipe to delete', title='Recipe to delete Title', prep_time=30, calories=200
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/recipes/{recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(Recipe.objects.filter(pk=recipe.pk).exists())

    def test_create_recipe_unauthorized(self):
        self.user.email_verified_at = None
        self.user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            '/recipes/',
            data={
                'name': 'New Recipe',
                'title': 'New Recipe Title',
                'categories': [self.category1.pk],
                'prep_time': 30,
                'calories': 200,
            },
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Recipe.objects.filter(name='New Recipe').exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRecipePhotoCUD(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.moderator = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator)
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.SUBMITTED,
        )

    def tearDown(self):
        media_utils.delete_test_media()

    def test_create_recipe_photo_with_number_adjustment(self):
        photo1 = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/photos/',
            data={'photo': media_utils.generate_test_image(), 'number': 1},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        photo1.refresh_from_db()
        self.assertEqual(photo1.number, 2)
        new_photo = RecipePhoto.objects.get(recipe=self.recipe, number=1)
        self.assertTrue(new_photo.photo)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)

    @override_settings(APP_MAX_RECIPE_PHOTOS=2)
    def test_create_recipe_photo_limit_exceeded(self):
        RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=2)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/photos/',
            data={'photo': media_utils.generate_test_image(), 'number': 3},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['photo limit exceeded.']})

    def test_update_recipe_photo_with_number_adjustment(self):
        photos = [
            RecipePhoto.objects.create(recipe=self.recipe, number=idx, photo=media_utils.generate_test_image())
            for idx in range(1, 7)
        ]
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.patch(
            f'/recipes/{self.recipe.pk}/photos/{photos[0].pk}/', data={'number': 4}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)
        for photo in photos:
            photo.refresh_from_db()
        for photo, position in zip(photos, [4, 1, 2, 3, 5, 6], strict=True):
            self.assertEqual(photo.number, position)
        response: Response = self.client.patch(
            f'/recipes/{self.recipe.pk}/photos/{photos[5].pk}/', data={'number': 2}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for photo in photos:
            photo.refresh_from_db()
        for photo, position in zip(photos, [5, 1, 3, 4, 6, 2], strict=True):
            self.assertEqual(photo.number, position)

    def test_delete_recipe_photo_and_adjust_numbers(self):
        RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        photo2 = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=2)
        photo3 = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=3)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(
            f'/recipes/{self.recipe.pk}/photos/{photo2.pk}/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        photo3.refresh_from_db()
        self.assertEqual(photo3.number, 2)
        self.assertFalse(RecipePhoto.objects.filter(pk=photo2.pk).exists())
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)

    def test_create_recipe_photo_unauthorized(self):
        self.user.email_verified_at = None
        self.user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/photos/',
            data={'photo': media_utils.generate_test_image(), 'number': 1},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(RecipePhoto.objects.filter(recipe=self.recipe).exists())

    def test_update_recipe_photo_unauthorized(self):
        photo = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.patch(
            f'/recipes/{self.recipe.pk}/photos/{photo.pk}/', data={'number': 2}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        photo.refresh_from_db()
        self.assertEqual(photo.number, 1)

    def test_delete_recipe_photo_unauthorized(self):
        photo = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(
            f'/recipes/{self.recipe.pk}/photos/{photo.pk}/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(RecipePhoto.objects.filter(pk=photo.pk).exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRecipeInstructionCUD(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.moderator = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator)
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.SUBMITTED,
        )

    def tearDown(self):
        media_utils.delete_test_media()

    def test_create_recipe_instruction_with_number_adjustment(self):
        instruction1 = RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction 01', content='This is the content of instruction 01.'
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/instructions/',
            data={'title': 'Instruction 02', 'number': 1, 'content': 'This is the content of instruction 02.'},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        instruction1.refresh_from_db()
        self.assertEqual(instruction1.number, 2)
        new_instruction = RecipeInstruction.objects.get(recipe=self.recipe, number=1)
        self.assertEqual(new_instruction.title, 'Instruction 02')
        self.assertEqual(new_instruction.content, 'This is the content of instruction 02.')
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)

    @override_settings(APP_MAX_RECIPE_INSTRUCTIONS=2)
    def test_create_recipe_instruction_limit_exceeded(self):
        RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction 01', content='This is the content of instruction 01.'
        )
        RecipeInstruction.objects.create(
            recipe=self.recipe, number=2, title='Instruction 02', content='This is the content of instruction 02.'
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/instructions/',
            data={'title': 'Instruction 03', 'number': 3, 'content': 'This is the content of instruction 03.'},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['instruction limit exceeded.']})

    def test_update_recipe_instruction_with_number_adjustment(self):
        instructions = [
            RecipeInstruction.objects.create(
                recipe=self.recipe,
                number=idx,
                title=f'Instruction {idx:02}',
                content=f'This is the content of instruction {idx:02}.',
            )
            for idx in range(1, 7)
        ]
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.patch(
            f'/recipes/{self.recipe.pk}/instructions/{instructions[3].pk}/',
            data={'number': 1},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)
        for instruction in instructions:
            instruction.refresh_from_db()
        for instruction, position in zip(instructions, [2, 3, 4, 1, 5, 6], strict=True):
            self.assertEqual(instruction.number, position)
        response: Response = self.client.patch(
            f'/recipes/{self.recipe.pk}/instructions/{instructions[0].pk}/',
            data={'number': 5},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for instruction in instructions:
            instruction.refresh_from_db()
        for instruction, position in zip(instructions, [5, 2, 3, 1, 4, 6], strict=True):
            self.assertEqual(instruction.number, position)

    def test_delete_recipe_instruction_and_adjust_numbers(self):
        instruction1 = RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction 01', content='This is the content of instruction 01.'
        )
        instruction2 = RecipeInstruction.objects.create(
            recipe=self.recipe, number=2, title='Instruction 02', content='This is the content of instruction 02.'
        )
        instruction3 = RecipeInstruction.objects.create(
            recipe=self.recipe, number=3, title='Instruction 03', content='This is the content of instruction 03.'
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(
            f'/recipes/{self.recipe.pk}/instructions/{instruction1.pk}/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        instruction2.refresh_from_db()
        instruction3.refresh_from_db()
        self.assertEqual(instruction2.number, 1)
        self.assertEqual(instruction3.number, 2)
        self.assertFalse(RecipeInstruction.objects.filter(pk=instruction1.pk).exists())
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)

    def test_create_recipe_instruction_unauthorized(self):
        self.user.email_verified_at = None
        self.user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/instructions/',
            data={'title': 'Instruction 01', 'number': 1, 'content': 'This is the content of instruction 01.'},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(RecipeInstruction.objects.filter(recipe=self.recipe).exists())

    def test_update_recipe_instruction_unauthorized(self):
        instruction = RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction 01', content='This is the content of instruction 01.'
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.patch(
            f'/recipes/{self.recipe.pk}/instructions/{instruction.pk}/', data={'number': 2}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        instruction.refresh_from_db()
        self.assertEqual(instruction.number, 1)

    def test_delete_recipe_instruction_unauthorized(self):
        instruction = RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction 01', content='This is the content of instruction 01.'
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(
            f'/recipes/{self.recipe.pk}/instructions/{instruction.pk}/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(RecipeInstruction.objects.filter(pk=instruction.pk).exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRecipeIngredients(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.moderator = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator)
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.SUBMITTED,
        )
        self.ingredient = Ingredient.objects.create(
            name='Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        self.ingredient2 = Ingredient.objects.create(
            name='Ingredient 2', unit='kg', photo=media_utils.generate_test_image()
        )

    def tearDown(self):
        media_utils.delete_test_media()

    def test_add_ingredient_to_recipe(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.put(
            f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient.pk}/',
            data={'amount': 4.27},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(RecipeIngredient.objects.filter(recipe=self.recipe, ingredient=self.ingredient).exists())
        recipe_ingredient = RecipeIngredient.objects.get(recipe=self.recipe, ingredient=self.ingredient)
        self.assertEqual(recipe_ingredient.amount, Decimal('4.27'))
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)

    def test_update_ingredient_in_recipe(self):
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.put(
            f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient.pk}/',
            data={'amount': '0.75'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['amount'], '0.75')
        # Sets the amount: 0.75, not 1.75.
        recipe_ingredient = RecipeIngredient.objects.get(recipe=self.recipe, ingredient=self.ingredient)
        self.assertEqual(recipe_ingredient.amount, Decimal('0.75'))
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)

    def test_delete_ingredient_from_recipe(self):
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(
            f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient.pk}/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(RecipeIngredient.objects.filter(recipe=self.recipe, ingredient=self.ingredient).exists())
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)

    def test_amount_must_be_positive(self):
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        for amount in (0, -0.7):
            response: Response = self.client.put(
                f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient.pk}/',
                data={'amount': amount},
                format='json',
                **headers,
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('amount', response.data)
        recipe_ingredient = RecipeIngredient.objects.get(recipe=self.recipe, ingredient=self.ingredient)
        self.assertEqual(recipe_ingredient.amount, Decimal('1.0'))
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.SUBMITTED)

    @override_settings(APP_MAX_RECIPE_INGREDIENTS=1)
    def test_recipe_ingredient_limit_exceeded(self):
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.put(
            f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient2.pk}/',
            data={'amount': 0.50},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['ingredient limit exceeded.']})
        self.assertFalse(RecipeIngredient.objects.filter(recipe=self.recipe, ingredient=self.ingredient2).exists())

    def test_add_ingredient_to_recipe_unauthorized(self):
        self.user.email_verified_at = None
        self.user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.put(
            f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient.pk}/',
            data={'amount': 1.0},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(RecipeIngredient.objects.filter(recipe=self.recipe).exists())

    def test_update_ingredient_in_recipe_unauthorized(self):
        recipe_ingredient = RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.put(
            f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient.pk}/',
            data={'amount': 1.0},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        recipe_ingredient.refresh_from_db()
        self.assertEqual(recipe_ingredient.amount, Decimal('1.0'))

    def test_delete_ingredient_from_recipe_unauthorized(self):
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(
            f'/recipes/{self.recipe.pk}/ingredients/{self.ingredient.pk}/', format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(RecipeIngredient.objects.filter(recipe=self.recipe, ingredient=self.ingredient).exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRecipeSubmission(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.moderator = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator)
        self.category = Category.objects.create(name='Test Category', photo=media_utils.generate_test_image())
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.UNSUBMITTED,
        )

    def tearDown(self):
        media_utils.delete_test_media()

    def test_successful_recipe_submission(self):
        self.recipe.categories.add(self.category)
        RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction', content='The content of the instruction.'
        )
        ingredient = Ingredient.objects.create(
            name='Test Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'submit_status': 'SUBMITTED'})
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.SUBMITTED)

    def test_successful_recipe_submission_by_moderator(self):
        recipe_by_moderator = Recipe.objects.create(
            name='Moderator Recipe',
            title='Moderator Recipe Title',
            user=self.moderator,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.UNSUBMITTED,
        )
        recipe_by_moderator.categories.add(self.category)
        ingredient = Ingredient.objects.create(
            name='Test Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        RecipePhoto.objects.create(recipe=recipe_by_moderator, photo=media_utils.generate_test_image(), number=1)
        RecipeInstruction.objects.create(
            recipe=recipe_by_moderator, number=1, title='Instruction', content='The content of the instruction.'
        )
        RecipeIngredient.objects.create(recipe=recipe_by_moderator, ingredient=ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(f'/recipes/{recipe_by_moderator.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        recipe_by_moderator.refresh_from_db()
        self.assertEqual(recipe_by_moderator.submit_status, SubmitStatuses.ACCEPTED)

    def test_recipe_submission_with_missing_categories(self):
        RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction', content='The content of the instruction.'
        )
        ingredient = Ingredient.objects.create(
            name='Test Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ["categories can't be empty."]})

    def test_recipe_submission_with_missing_photos(self):
        self.recipe.categories.add(self.category)
        RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction', content='The content of the instruction.'
        )
        ingredient = Ingredient.objects.create(
            name='Test Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ["photos can't be empty."]})

    def test_recipe_submission_with_missing_instructions(self):
        self.recipe.categories.add(self.category)
        RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        ingredient = Ingredient.objects.create(
            name='Test Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=ingredient, amount=1.0)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ["instructions can't be empty."]})

    def test_recipe_submission_with_missing_ingredients(self):
        self.recipe.categories.add(self.category)
        RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        RecipeInstruction.objects.create(
            recipe=self.recipe, number=1, title='Instruction', content='The content of the instruction.'
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ["ingredients can't be empty."]})

    def test_recipe_submission_already_submitted(self):
        self.recipe.submit_status = SubmitStatuses.SUBMITTED
        self.recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

    def test_recipe_submission_unauthorized(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)
        self.user.email_verified_at = None
        self.user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/submit/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.UNSUBMITTED)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestRecipeAcceptOrDenyDecision(APITestCase):
    def setUp(self):
        self.moderator = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator)
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.SUBMITTED,
        )

    def tearDown(self):
        media_utils.delete_test_media()

    def test_accept_recipe_as_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/accept/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.ACCEPTED)

    def test_accept_recipe_unauthorized(self):
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/accept/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.SUBMITTED)

    def test_accept_already_accepted_recipe(self):
        self.recipe.submit_status = SubmitStatuses.ACCEPTED
        self.recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/accept/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.ACCEPTED)

    def test_deny_recipe_as_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/deny/',
            data={'deny_message': 'Recipe needs improvement.'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.DENIED)
        self.assertEqual(self.recipe.deny_message, 'Recipe needs improvement.')

    def test_deny_recipe_unauthorized(self):
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/deny/', data={'deny_message': 'Recipe needs improvement.'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.SUBMITTED)

    def test_deny_already_accepted_recipe(self):
        self.recipe.submit_status = SubmitStatuses.ACCEPTED
        self.recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/deny/', data={'deny_message': 'This should fail.'}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.submit_status, SubmitStatuses.ACCEPTED)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestCookRecipe(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.ingredient1 = Ingredient.objects.create(
            name='Ingredient 1', unit='kg', photo=media_utils.generate_test_image()
        )
        self.ingredient2 = Ingredient.objects.create(
            name='Ingredient 2', unit='g', photo=media_utils.generate_test_image()
        )
        self.ingredient3 = Ingredient.objects.create(
            name='Ingredient 3', unit='mg', photo=media_utils.generate_test_image()
        )
        self.ingredient4 = Ingredient.objects.create(
            name='Ingredient 4', unit='l', photo=media_utils.generate_test_image()
        )
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient1, amount=Decimal('2.0'))
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient2, amount=Decimal('1.8'))
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient3, amount=Decimal('3.0'))
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient4, amount=Decimal('1.0'))
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.ACCEPTED,
        )
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient1, amount=Decimal('0.5'))
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient2, amount=Decimal('0.9'))
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient3, amount=Decimal('0.8'))

    def tearDown(self):
        media_utils.delete_test_media()

    def test_cook_recipe_successful(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/cook/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient1).amount, Decimal('1.5'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient2).amount, Decimal('0.9'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient3).amount, Decimal('2.2'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient4).amount, Decimal('1.0'))

    def test_cook_recipe_successful_with_servings(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/cook/', data={'servings': 2}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient1).amount, Decimal('1.0'))
        self.assertFalse(UserIngredient.objects.filter(user=self.user, ingredient=self.ingredient2).exists())
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient3).amount, Decimal('1.4'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient4).amount, Decimal('1.0'))

    def test_cook_recipe_insufficient_ingredient(self):
        UserIngredient.objects.filter(user=self.user, ingredient=self.ingredient2).update(amount=Decimal('0.5'))
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/cook/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['insufficient ingredients.']})
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient1).amount, Decimal('2.0'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient2).amount, Decimal('0.5'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient3).amount, Decimal('3.0'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient4).amount, Decimal('1.0'))

    def test_cook_recipe_insufficient_ingredient_with_servings(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            f'/recipes/{self.recipe.pk}/cook/', data={'servings': 3}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['insufficient ingredients.']})
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient1).amount, Decimal('2.0'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient2).amount, Decimal('1.8'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient3).amount, Decimal('3.0'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient4).amount, Decimal('1.0'))

    def test_cook_recipe_missing_ingredient(self):
        UserIngredient.objects.filter(user=self.user, ingredient=self.ingredient2).delete()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/cook/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['insufficient ingredients.']})
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient1).amount, Decimal('2.0'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient3).amount, Decimal('3.0'))
        self.assertEqual(UserIngredient.objects.get(user=self.user, ingredient=self.ingredient4).amount, Decimal('1.0'))

    def test_cook_recipe_unauthorized(self):
        self.user.email_verified_at = None
        self.user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(f'/recipes/{self.recipe.pk}/cook/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRecipeFavour(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.ACCEPTED,
        )

    def tearDown(self):
        media_utils.delete_test_media()

    def favourite(self, method, recipe_id=None, **headers):
        url = f'/recipes/{recipe_id or self.recipe.pk}/favourite/'
        headers = headers or {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        return getattr(self.client, method)(url, format='json', **headers)

    def test_add_recipe_to_favourites(self):
        for _ in range(2):  # idempotent
            self.assertEqual(self.favourite('put').status_code, status.HTTP_204_NO_CONTENT)
        self.assertTrue(self.recipe.favoured_by.filter(pk=self.user.pk).exists())

    def test_remove_recipe_from_favourites(self):
        self.recipe.favoured_by.add(self.user)
        self.assertEqual(self.favourite('delete').status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(self.recipe.favoured_by.filter(pk=self.user.pk).exists())

    def test_favour_non_existent_recipe(self):
        self.assertEqual(self.favourite('put', 999).status_code, status.HTTP_404_NOT_FOUND)
        self.recipe.favoured_by.add(self.user)
        self.recipe.submit_status = SubmitStatuses.UNSUBMITTED
        self.recipe.save()
        self.assertEqual(self.favourite('put').status_code, status.HTTP_404_NOT_FOUND)
        # An unpublished recipe can still be removed from favourites.
        self.assertEqual(self.favourite('delete').status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(self.recipe.favoured_by.exists())

    def test_favour_recipe_unauthorized(self):
        response: Response = self.client.put(f'/recipes/{self.recipe.pk}/favourite/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        unverified_user = User.objects.create(email='unverified@example.com', name='Unverified User')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(unverified_user)}'}
        self.assertEqual(self.favourite('put', **headers).status_code, status.HTTP_403_FORBIDDEN)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestRecipeDetail(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.moderator = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator)
        self.other_user = User.objects.create(
            email='other_user@example.com', name='Other User', email_verified_at=timezone.now()
        )
        self.other_user_token = security.generate_token(self.other_user)
        self.category1 = Category.objects.create(name='Category1', photo=media_utils.generate_test_image())
        self.category2 = Category.objects.create(name='Category2', photo=media_utils.generate_test_image())
        self.ingredient1 = Ingredient.objects.create(
            name='Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        self.ingredient2 = Ingredient.objects.create(
            name='Ingredient2', unit='g', photo=media_utils.generate_test_image()
        )
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.ACCEPTED,
        )
        self.recipe.categories.add(self.category1, self.category2)
        self.recipe.favoured_by.add(self.user, self.moderator)
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient1, amount=3.0)
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient2, amount=1.1)
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient1, amount=1.5)
        RecipeIngredient.objects.create(recipe=self.recipe, ingredient=self.ingredient2, amount=0.5)
        self.photo1 = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=2)
        self.photo2 = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)
        self.instruction1 = RecipeInstruction.objects.create(
            recipe=self.recipe,
            title='Instruction 3',
            content='Step 3',
            number=3,
            photo=media_utils.generate_test_image(),
        )
        self.instruction2 = RecipeInstruction.objects.create(
            recipe=self.recipe,
            title='Instruction 1',
            content='Step 1',
            number=1,
            photo=media_utils.generate_test_image(),
        )
        self.instruction3 = RecipeInstruction.objects.create(
            recipe=self.recipe, title='Instruction 2', content='Step 2', number=2
        )
        self.rating1 = Rating.objects.create(user=self.other_user, recipe=self.recipe, stars=4, content='Good recipe!')
        self.rating2 = Rating.objects.create(user=self.user, recipe=self.recipe, stars=2, content='Good recipe2!')

    def tearDown(self):
        media_utils.delete_test_media()

    def test_get_recipe_detail_success(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.get(f'/recipes/{self.recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data,
            {
                'id': self.recipe.pk,
                'photo': api_url(self.photo2.photo.url),
                'user': {
                    'id': self.user.pk,
                    'photo': None,
                    'name': 'Regular User',
                    'created_at': api_datetime(self.user.created_at),
                },
                'name': 'Test Recipe',
                'title': 'Test Recipe Title',
                'prep_time': 30,
                'calories': 200,
                'created_at': api_datetime(self.recipe.created_at),
                'submit_status': 'ACCEPTED',
                'deny_message': None,
                'rating_count': 2,
                'avg_rating': 3.0,
                'favoured': True,
                'cookable_portions': 2,
                'favoured_count': 2,
                'categories': [
                    {'id': self.category1.pk, 'photo': api_url(self.category1.photo.url), 'name': 'Category1'},
                    {'id': self.category2.pk, 'photo': api_url(self.category2.photo.url), 'name': 'Category2'},
                ],
                'ingredients': [
                    {
                        'ingredient': {
                            'id': self.ingredient1.pk,
                            'photo': api_url(self.ingredient1.photo.url),
                            'unit': 'kg',
                            'name': 'Ingredient',
                        },
                        'amount': '1.50',
                    },
                    {
                        'ingredient': {
                            'id': self.ingredient2.pk,
                            'photo': api_url(self.ingredient2.photo.url),
                            'unit': 'g',
                            'name': 'Ingredient2',
                        },
                        'amount': '0.50',
                    },
                ],
                'photos': [
                    {'id': self.photo2.pk, 'number': 1, 'photo': api_url(self.photo2.photo.url)},
                    {'id': self.photo1.pk, 'number': 2, 'photo': api_url(self.photo1.photo.url)},
                ],
                'instructions': [
                    {
                        'id': self.instruction2.pk,
                        'number': 1,
                        'photo': api_url(self.instruction2.photo.url),
                        'title': 'Instruction 1',
                        'content': 'Step 1',
                    },
                    {
                        'id': self.instruction3.pk,
                        'number': 2,
                        'photo': None,
                        'title': 'Instruction 2',
                        'content': 'Step 2',
                    },
                    {
                        'id': self.instruction1.pk,
                        'number': 3,
                        'photo': api_url(self.instruction1.photo.url),
                        'title': 'Instruction 3',
                        'content': 'Step 3',
                    },
                ],
            },
        )

    def test_get_recipe_detail_as_other_user_denied_access(self):
        self.recipe.submit_status = SubmitStatuses.UNSUBMITTED
        self.recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.other_user_token}'}
        response: Response = self.client.get(f'/recipes/{self.recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_recipe_detail_as_moderator_success(self):
        self.recipe.submit_status = SubmitStatuses.SUBMITTED
        self.recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.get(f'/recipes/{self.recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_get_recipe_detail_as_moderator_denied_access(self):
        self.recipe.submit_status = SubmitStatuses.DENIED
        self.recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.get(f'/recipes/{self.recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_recipe_detail_as_admin_success(self):
        self.recipe.submit_status = SubmitStatuses.SUBMITTED
        self.recipe.save()
        headers = {'HTTP_ADMINCODE': 'TEST_ADMIN_CODE'}
        response: Response = self.client.get(f'/recipes/{self.recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_get_recipe_detail_as_owner_success_for_denied_recipe(self):
        self.recipe.submit_status = SubmitStatuses.DENIED
        self.recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.get(f'/recipes/{self.recipe.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_get_recipe_detail_unauthorized(self):
        response: Response = self.client.get(f'/recipes/{self.recipe.pk}/', format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data['favoured'])
        self.assertIsNone(response.data['cookable_portions'])


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRatingCUD(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.other_user = User.objects.create(
            email='other_user@example.com', name='Other User', email_verified_at=timezone.now()
        )
        self.other_user_token = security.generate_token(self.other_user)
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.ACCEPTED,
        )

    def tearDown(self):
        media_utils.delete_test_media()

    def test_create_rating_successful(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            '/ratings/',
            data={'recipe': self.recipe.pk, 'stars': 4, 'content': 'Great recipe!'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('id', response.data)
        rating = Rating.objects.get(pk=response.data['id'])
        self.assertEqual(rating.stars, 4)
        self.assertEqual(rating.content, 'Great recipe!')
        self.assertEqual(rating.user, self.user)
        self.assertIsNone(rating.edited_at)

    @override_settings(APP_LIMIT_RATINGS=(0, 24))
    def test_create_rating_limit_exceeded(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            '/ratings/',
            data={'recipe': self.recipe.pk, 'stars': 4, 'content': 'Great recipe!'},
            format='json',
            **headers,
        )
        assert_quota_exceeded(self, response, limit=0, hours=24)

    def test_create_rating_recipe_already_rated(self):
        Rating.objects.create(user=self.user, recipe=self.recipe, stars=5, content='Already rated!')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            '/ratings/',
            data={'recipe': self.recipe.pk, 'stars': 4, 'content': 'Great recipe!'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['recipe already rated.']})

    def test_update_rating_successful(self):
        rating = Rating.objects.create(user=self.user, recipe=self.recipe, stars=4, content='Great recipe!')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.patch(
            f'/ratings/{rating.pk}/', data={'stars': 5, 'content': 'Updated review!'}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rating.refresh_from_db()
        self.assertEqual(rating.stars, 5)
        self.assertEqual(rating.content, 'Updated review!')
        self.assertIsNotNone(rating.edited_at)
        self.assertAlmostEqual(rating.edited_at, timezone.now(), delta=timedelta(seconds=1))

    def test_delete_rating_successful(self):
        rating = Rating.objects.create(user=self.user, recipe=self.recipe, stars=4, content='Great recipe!')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(f'/ratings/{rating.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Rating.objects.filter(pk=rating.pk).exists())

    def test_create_rating_unauthorized(self):
        self.user.email_verified_at = None
        self.user.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post(
            '/ratings/',
            data={'recipe': self.recipe.pk, 'stars': 4, 'content': 'Great recipe!'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Rating.objects.filter(recipe=self.recipe, user=self.user).exists())

    def test_update_rating_unauthorized(self):
        rating = Rating.objects.create(user=self.user, recipe=self.recipe, stars=4, content='Great recipe!')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.other_user_token}'}
        response: Response = self.client.patch(
            f'/ratings/{rating.pk}/', data={'stars': 5, 'content': 'Unauthorized update!'}, format='json', **headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        rating.refresh_from_db()
        self.assertNotEqual(rating.stars, 5)
        self.assertNotEqual(rating.content, 'Unauthorized update!')
        self.assertIsNone(rating.edited_at)

    def test_delete_rating_unauthorized(self):
        rating = Rating.objects.create(user=self.user, recipe=self.recipe, stars=4, content='Great recipe!')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.other_user_token}'}
        response: Response = self.client.delete(f'/ratings/{rating.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(Rating.objects.filter(pk=rating.pk).exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRatingLike(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.recipe = Recipe.objects.create(
            name='Test Recipe',
            title='Test Recipe Title',
            user=self.user,
            prep_time=30,
            calories=200,
            submit_status=SubmitStatuses.ACCEPTED,
        )
        self.rating = Rating.objects.create(user=self.user, recipe=self.recipe, stars=4, content='Great recipe!')

    def tearDown(self):
        media_utils.delete_test_media()

    def like(self, method, rating_id=None, **headers):
        url = f'/ratings/{rating_id or self.rating.pk}/like/'
        headers = headers or {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        return getattr(self.client, method)(url, format='json', **headers)

    def test_add_rating_to_liked(self):
        for _ in range(2):  # idempotent
            self.assertEqual(self.like('put').status_code, status.HTTP_204_NO_CONTENT)
        self.assertTrue(self.rating.liked_by.filter(pk=self.user.pk).exists())

    def test_remove_rating_from_liked(self):
        self.rating.liked_by.add(self.user)
        self.assertEqual(self.like('delete').status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(self.rating.liked_by.filter(pk=self.user.pk).exists())

    def test_like_non_existent_rating(self):
        self.assertEqual(self.like('put', 999).status_code, status.HTTP_404_NOT_FOUND)
        self.rating.liked_by.add(self.user)
        self.recipe.submit_status = SubmitStatuses.UNSUBMITTED
        self.recipe.save()
        self.assertEqual(self.like('put').status_code, status.HTTP_404_NOT_FOUND)
        # The like can still be taken back.
        self.assertEqual(self.like('delete').status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(self.rating.liked_by.exists())

    def test_like_rating_unauthorized(self):
        response: Response = self.client.put(f'/ratings/{self.rating.pk}/like/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestRecipeBehaviour(APITestCase):
    def setUp(self):
        self.owner = User.objects.create(email='owner@example.com', name='Owner', email_verified_at=timezone.now())
        self.owner_headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.owner)}'}
        self.other = User.objects.create(email='other@example.com', name='Other', email_verified_at=timezone.now())
        self.other_headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.other)}'}
        self.moderator = User.objects.create(
            email='mod@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.moderator)}'}
        self.category = Category.objects.create(name='Category', photo=media_utils.generate_test_image())
        self.ingredient = Ingredient.objects.create(name='Salt', unit='g', photo=media_utils.generate_test_image())

    def tearDown(self):
        media_utils.delete_test_media()

    def recipe(self, submit_status=SubmitStatuses.ACCEPTED, user=None, complete=False):
        recipe = Recipe.objects.create(
            user=user or self.owner,
            name='Recipe',
            title='A recipe title',
            prep_time=10,
            calories=100,
            submit_status=submit_status,
        )
        if complete:
            recipe.categories.add(self.category)
            RecipePhoto.objects.create(recipe=recipe, photo=media_utils.generate_test_image(), number=1)
            RecipeInstruction.objects.create(
                recipe=recipe, number=1, title='Step one', content='Do the first thing, carefully.'
            )
            RecipeIngredient.objects.create(recipe=recipe, ingredient=self.ingredient, amount=1)
        return recipe

    def listed(self, params=None, **headers):
        response: Response = self.client.get('/recipes/', params or {}, **headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return [row['id'] for row in response.data['results']]

    def test_create_returns_the_draft(self):
        data = {
            'name': 'Soup',
            'title': 'A warming soup',
            'categories': [self.category.pk],
            'prep_time': 5,
            'calories': 50,
        }
        response: Response = self.client.post('/recipes/', data, format='json', **self.owner_headers)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['submit_status'], 'UNSUBMITTED')
        self.assertEqual(response.data['categories'][0]['id'], self.category.pk)
        self.assertEqual(response.data['photos'], [])
        self.assertIsNone(response.data['avg_rating'])

    def test_full_put_is_not_offered(self):
        recipe = self.recipe(SubmitStatuses.UNSUBMITTED)
        response: Response = self.client.put(
            f'/recipes/{recipe.pk}/', {'name': 'New'}, format='json', **self.owner_headers
        )
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_editing_a_published_recipe_unpublishes_it(self):
        recipe = self.recipe()
        response: Response = self.client.patch(
            f'/recipes/{recipe.pk}/', {'calories': 120}, format='json', **self.owner_headers
        )
        self.assertEqual(response.data['submit_status'], 'UNSUBMITTED')
        self.assertNotIn(recipe.pk, self.listed())

    def test_part_without_number_is_appended(self):
        recipe = self.recipe(SubmitStatuses.UNSUBMITTED)
        RecipePhoto.objects.create(recipe=recipe, photo=media_utils.generate_test_image(), number=1)
        response: Response = self.client.post(
            f'/recipes/{recipe.pk}/photos/',
            {'photo': media_utils.generate_test_image()},
            format='multipart',
            **self.owner_headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['number'], 2)

    def test_part_of_another_recipe_is_not_found(self):
        mine, theirs = self.recipe(SubmitStatuses.UNSUBMITTED), self.recipe(SubmitStatuses.UNSUBMITTED, self.other)
        photo = RecipePhoto.objects.create(recipe=theirs, photo=media_utils.generate_test_image(), number=1)
        response: Response = self.client.delete(f'/recipes/{mine.pk}/photos/{photo.pk}/', **self.owner_headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(RecipePhoto.objects.filter(pk=photo.pk).exists())

    def test_removing_an_unused_ingredient_is_not_found(self):
        recipe = self.recipe(SubmitStatuses.UNSUBMITTED)
        response: Response = self.client.delete(
            f'/recipes/{recipe.pk}/ingredients/{self.ingredient.pk}/', **self.owner_headers
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.data['detail'], 'the recipe does not use this ingredient.')

    def test_moderator_submission_is_published_directly(self):
        recipe = self.recipe(SubmitStatuses.UNSUBMITTED, self.moderator, complete=True)
        response: Response = self.client.post(f'/recipes/{recipe.pk}/submit/', **self.moderator_headers)
        self.assertEqual(response.data, {'submit_status': 'ACCEPTED'})

    def test_review_flow_and_deny_message_visibility(self):
        recipe = self.recipe(SubmitStatuses.UNSUBMITTED, complete=True)
        self.client.post(f'/recipes/{recipe.pk}/submit/', **self.owner_headers)
        response: Response = self.client.post(
            f'/recipes/{recipe.pk}/deny/',
            {'deny_message': 'Needs more detail.'},
            format='json',
            **self.moderator_headers,
        )
        self.assertEqual(response.data, {'submit_status': 'DENIED'})
        response = self.client.get(f'/recipes/{recipe.pk}/', **self.owner_headers)
        self.assertEqual(response.data['deny_message'], 'Needs more detail.')
        # Denied recipes are the owner's business only.
        response = self.client.get(f'/recipes/{recipe.pk}/', **self.moderator_headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        # Accepting a denied recipe: the moderator can't see it any more.
        response = self.client.post(f'/recipes/{recipe.pk}/accept/', **self.moderator_headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_list_visibility(self):
        published = self.recipe()
        draft = self.recipe(SubmitStatuses.UNSUBMITTED)
        submitted = self.recipe(SubmitStatuses.SUBMITTED, self.other)
        self.assertEqual(self.listed(), [published.pk])
        self.assertEqual(
            self.listed({'user': self.owner.pk, 'submit_status': 'UNSUBMITTED'}, **self.owner_headers), [draft.pk]
        )
        self.assertEqual(self.listed({'submit_status': 'SUBMITTED'}, **self.moderator_headers), [submitted.pk])
        self.assertEqual(self.listed({'submit_status': 'SUBMITTED'}, HTTP_ADMINCODE='TEST_ADMIN_CODE'), [submitted.pk])
        response: Response = self.client.get('/recipes/', {'submit_status': 'SUBMITTED'}, **self.other_headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_detail_avg_rating_is_null_without_ratings(self):
        response: Response = self.client.get(f'/recipes/{self.recipe().pk}/', **self.owner_headers)
        self.assertIsNone(response.data['avg_rating'])
        self.assertEqual(response.data['rating_count'], 0)
        self.assertIsNone(response.data['cookable_portions'])

    def test_detail_queries_do_not_grow_with_parts(self):
        recipe = self.recipe(complete=True)

        def queries():
            with CaptureQueriesContext(connection) as context:
                self.assertEqual(self.client.get(f'/recipes/{recipe.pk}/', **self.owner_headers).status_code, 200)
            return len(context)

        before = queries()
        for number in range(2, 6):
            RecipePhoto.objects.create(recipe=recipe, photo='recipe/x.jpg', number=number)
            RecipeInstruction.objects.create(
                recipe=recipe, number=number, title=f'Step {number}', content='More things to do, in order.'
            )
            other = Ingredient.objects.create(name=f'Spice {number}', unit='g', photo='ingredient/x.jpg')
            RecipeIngredient.objects.create(recipe=recipe, ingredient=other, amount=1)
            recipe.categories.add(Category.objects.create(name=f'Category {number}', photo='category/x.jpg'))
        self.assertEqual(queries(), before)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestRatingBehaviour(APITestCase):
    def setUp(self):
        self.author = User.objects.create(email='author@example.com', name='Author', email_verified_at=timezone.now())
        self.rater = User.objects.create(email='rater@example.com', name='Rater', email_verified_at=timezone.now())
        self.headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.rater)}'}
        self.recipe = Recipe.objects.create(
            user=self.author,
            name='Recipe',
            title='A recipe title',
            prep_time=10,
            calories=100,
            submit_status=SubmitStatuses.ACCEPTED,
        )
        self.photo = RecipePhoto.objects.create(recipe=self.recipe, photo=media_utils.generate_test_image(), number=1)

    def tearDown(self):
        media_utils.delete_test_media()

    def rate(self, **data):
        return self.client.post(
            '/ratings/', {'recipe': self.recipe.pk, 'stars': 4, **data}, format='json', **self.headers
        )

    def test_create_returns_the_rating(self):
        response: Response = self.rate(content='Lovely and simple.')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['user']['id'], self.rater.pk)
        self.assertEqual(response.data['recipe']['id'], self.recipe.pk)
        self.assertEqual(response.data['recipe']['photo'], api_url(self.photo.photo.url))
        self.assertEqual(response.data['like_count'], 0)
        self.assertFalse(response.data['liked'])

    def test_only_published_recipes_can_be_rated(self):
        self.recipe.submit_status = SubmitStatuses.SUBMITTED
        self.recipe.save()
        response: Response = self.rate()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('recipe', response.data)

    def test_stars_are_zero_to_five(self):
        self.assertEqual(self.rate(stars=6).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.rate(stars=-1).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.rate(stars=0).status_code, status.HTTP_201_CREATED)

    def test_rating_stays_on_its_recipe(self):
        rating = Rating.objects.create(user=self.rater, recipe=self.recipe, stars=3)
        other = Recipe.objects.create(
            user=self.author, name='Other', title='Another recipe', prep_time=1, calories=1, submit_status='ACCEPTED'
        )
        response: Response = self.client.patch(
            f'/ratings/{rating.pk}/', {'recipe': other.pk, 'stars': 5}, format='json', **self.headers
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rating.refresh_from_db()
        self.assertEqual((rating.recipe_id, rating.stars), (self.recipe.pk, 5))

    def test_author_can_still_edit_after_unpublishing(self):
        rating = Rating.objects.create(user=self.rater, recipe=self.recipe, stars=3)
        self.recipe.mark_edited()
        response: Response = self.client.patch(f'/ratings/{rating.pk}/', {'stars': 1}, format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # But nobody can read it while the recipe is unpublished.
        self.assertEqual(self.client.get(f'/ratings/{rating.pk}/').status_code, status.HTTP_404_NOT_FOUND)

    def test_star_only_ratings_are_hidden_by_default(self):
        star_only = Rating.objects.create(user=self.rater, recipe=self.recipe, stars=3)
        empty_text = Rating.objects.create(user=self.author, recipe=self.recipe, stars=3, content='')
        response: Response = self.client.get('/ratings/')
        self.assertEqual(response.data['count'], 0)
        response = self.client.get('/ratings/', {'has_content': 'false'})
        self.assertEqual({row['id'] for row in response.data['results']}, {star_only.pk, empty_text.pk})

    def test_liked_filter_is_ignored_when_anonymous(self):
        Rating.objects.create(user=self.rater, recipe=self.recipe, stars=3, content='Pretty good overall.')
        response: Response = self.client.get('/ratings/', {'liked': 'true'})
        self.assertEqual(response.data['count'], 1)
        self.assertIsNone(response.data['results'][0]['liked'])
