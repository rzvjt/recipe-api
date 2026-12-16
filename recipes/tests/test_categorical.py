from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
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
from recipes.models.recipe import Recipe, RecipeIngredient, SubmitStatuses
from recipes.models.user import User


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestCategoryCUD(APITestCase):
    def setUp(self):
        self.moderator_user = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator_user)
        self.regular_user = User.objects.create(
            email='user@example.com', name='Regular User', email_verified_at=timezone.now()
        )
        self.user_token = security.generate_token(self.regular_user)

    def tearDown(self):
        media_utils.delete_test_media()

    def test_create_category_as_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(
            '/categories/',
            data={
                'name': 'New Category',
                'about': 'This is a new category.',
                'photo': media_utils.generate_test_image(),
            },
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('id', response.data)
        new_category = Category.objects.get(pk=response.data['id'])
        self.assertEqual(new_category.name, 'New Category')
        self.assertEqual(new_category.about, 'This is a new category.')
        self.assertTrue(new_category.photo)

    def test_update_category_as_moderator(self):
        category = Category.objects.create(
            name='Original Category', about='Original about', photo=media_utils.generate_test_image()
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.patch(
            f'/categories/{category.pk}/',
            data={'name': 'Updated Category', 'about': 'This is the updated category.'},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        category.refresh_from_db()
        self.assertEqual(category.name, 'Updated Category')
        self.assertEqual(category.about, 'This is the updated category.')
        self.assertTrue(category.photo)

    def test_delete_category_as_moderator(self):
        category = Category.objects.create(
            name='Category to delete', about='To be deleted', photo=media_utils.generate_test_image()
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/categories/{category.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())

    def test_delete_category_with_accepted_recipes_as_moderator(self):
        category = Category.objects.create(
            name='Category with Recipe', about='Cannot delete', photo=media_utils.generate_test_image()
        )
        recipe = Recipe.objects.create(user=self.regular_user, name='Recipe', title='Title', prep_time=10, calories=100)
        recipe.categories.add(category)
        recipe.submit_status = SubmitStatuses.ACCEPTED
        recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/categories/{category.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Category.objects.filter(pk=category.pk).exists())

    def test_create_category_unauthorized(self):
        data = {'name': 'Unauthorized Category', 'photo': media_utils.generate_test_image()}
        response: Response = self.client.post('/categories/', data=data, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Category.objects.filter(name='Unauthorized Category').exists())
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post('/categories/', data=data, format='multipart', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_update_category_unauthorized(self):
        category = Category.objects.create(
            name='Original Category', about='Original about', photo=media_utils.generate_test_image()
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.patch(
            f'/categories/{category.pk}/',
            data={'name': 'Unauthorized Update', 'about': 'This should fail.'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        category.refresh_from_db()
        self.assertNotEqual(category.name, 'Unauthorized Update')
        self.assertNotEqual(category.about, 'This should fail.')

    def test_delete_category_unauthorized(self):
        category = Category.objects.create(
            name='Category to delete', about='To be deleted', photo=media_utils.generate_test_image()
        )
        response: Response = self.client.delete(f'/categories/{category.pk}/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(f'/categories/{category.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Category.objects.filter(pk=category.pk).exists())

    def test_delete_category_with_no_accepted_recipes_as_moderator(self):
        category = Category.objects.create(
            name='Category with Recipe', about='Can delete', photo=media_utils.generate_test_image()
        )
        recipe = Recipe.objects.create(user=self.regular_user, name='Recipe', title='Title', prep_time=10, calories=100)
        recipe.categories.add(category)
        recipe.submit_status = SubmitStatuses.SUBMITTED
        recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/categories/{category.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())
        self.assertTrue(Recipe.objects.filter(pk=recipe.pk).exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestCategoryFavour(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.user_token = security.generate_token(self.user)
        self.category = Category.objects.create(name='Category', photo=media_utils.generate_test_image())

    def tearDown(self):
        media_utils.delete_test_media()

    def test_add_category_to_favourites(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.put(f'/categories/{self.category.pk}/favourite/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertTrue(self.category.favoured_by.filter(pk=self.user.pk).exists())

    def test_remove_category_from_favourites(self):
        self.category.favoured_by.add(self.user)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(f'/categories/{self.category.pk}/favourite/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(self.category.favoured_by.filter(pk=self.user.pk).exists())

    def test_favour_non_existent_category(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.put('/categories/999/favourite/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_favour_category_unauthorized(self):
        response: Response = self.client.put(f'/categories/{self.category.pk}/favourite/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        unverified_user = User.objects.create(email='unverified@example.com', name='Unverified User')
        unverified_token = security.generate_token(unverified_user)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {unverified_token}'}
        response: Response = self.client.put(f'/categories/{self.category.pk}/favourite/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestIngredientCUD(APITestCase):
    def setUp(self):
        self.moderator_user = User.objects.create(
            email='moderator@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_token = security.generate_token(self.moderator_user)
        self.regular_user = User.objects.create(
            email='user@example.com', name='Regular User', email_verified_at=timezone.now()
        )
        self.user_token = security.generate_token(self.regular_user)

    def tearDown(self):
        media_utils.delete_test_media()

    def test_create_ingredient_as_moderator(self):
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.post(
            '/ingredients/',
            data={
                'name': 'New Ingredient',
                'about': 'This is a new ingredient.',
                'unit': 'kg',
                'photo': media_utils.generate_test_image(),
            },
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('id', response.data)
        new_ingredient = Ingredient.objects.get(pk=response.data['id'])
        self.assertEqual(new_ingredient.name, 'New Ingredient')
        self.assertEqual(new_ingredient.about, 'This is a new ingredient.')
        self.assertEqual(new_ingredient.unit, 'kg')
        self.assertTrue(new_ingredient.photo)

    def test_update_ingredient_as_moderator(self):
        ingredient = Ingredient.objects.create(
            name='Original Ingredient', about='Original about', unit='kg', photo=media_utils.generate_test_image()
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.patch(
            f'/ingredients/{ingredient.pk}/',
            data={'name': 'Updated Ingredient', 'about': 'This is the updated ingredient.'},
            format='multipart',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ingredient.refresh_from_db()
        self.assertEqual(ingredient.name, 'Updated Ingredient')
        self.assertEqual(ingredient.about, 'This is the updated ingredient.')
        self.assertTrue(ingredient.photo)

    def test_delete_ingredient_as_moderator(self):
        ingredient = Ingredient.objects.create(
            name='Ingredient to delete', about='To be deleted', unit='kg', photo=media_utils.generate_test_image()
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/ingredients/{ingredient.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Ingredient.objects.filter(pk=ingredient.pk).exists())

    def test_delete_ingredient_with_accepted_recipes_as_moderator(self):
        ingredient = Ingredient.objects.create(
            name='Ingredient with Recipe', about='Cannot delete', unit='kg', photo=media_utils.generate_test_image()
        )
        recipe = Recipe.objects.create(user=self.regular_user, name='Recipe', title='Title', prep_time=10, calories=100)
        RecipeIngredient.objects.create(recipe=recipe, ingredient=ingredient, amount=1.0)
        recipe.submit_status = SubmitStatuses.ACCEPTED
        recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/ingredients/{ingredient.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Ingredient.objects.filter(pk=ingredient.pk).exists())

    def test_create_ingredient_unauthorized(self):
        data = {'name': 'Unauthorized Ingredient', 'unit': 'kg', 'photo': media_utils.generate_test_image()}
        response: Response = self.client.post('/ingredients/', data=data, format='multipart')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Ingredient.objects.filter(name='Unauthorized Ingredient').exists())
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.post('/ingredients/', data=data, format='multipart', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_update_ingredient_unauthorized(self):
        ingredient = Ingredient.objects.create(
            name='Original Ingredient', about='Original about', unit='kg', photo=media_utils.generate_test_image()
        )
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.patch(
            f'/ingredients/{ingredient.pk}/',
            data={'name': 'Unauthorized Update', 'about': 'This should fail.'},
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        ingredient.refresh_from_db()
        self.assertNotEqual(ingredient.name, 'Unauthorized Update')
        self.assertNotEqual(ingredient.about, 'This should fail.')

    def test_delete_ingredient_unauthorized(self):
        ingredient = Ingredient.objects.create(
            name='Ingredient to delete', about='To be deleted', unit='kg', photo=media_utils.generate_test_image()
        )
        response: Response = self.client.delete(f'/ingredients/{ingredient.pk}/', format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.user_token}'}
        response: Response = self.client.delete(f'/ingredients/{ingredient.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Ingredient.objects.filter(pk=ingredient.pk).exists())

    def test_delete_ingredient_with_no_accepted_recipes_as_moderator(self):
        ingredient = Ingredient.objects.create(
            name='Ingredient with Recipe', about='Can delete', unit='kg', photo=media_utils.generate_test_image()
        )
        recipe = Recipe.objects.create(user=self.regular_user, name='Recipe', title='Title', prep_time=10, calories=100)
        RecipeIngredient.objects.create(recipe=recipe, ingredient=ingredient, amount=1.0)
        recipe.submit_status = SubmitStatuses.SUBMITTED
        recipe.save()
        headers = {'HTTP_AUTHORIZATION': f'Bearer {self.moderator_token}'}
        response: Response = self.client.delete(f'/ingredients/{ingredient.pk}/', format='json', **headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Ingredient.objects.filter(pk=ingredient.pk).exists())
        self.assertTrue(Recipe.objects.filter(pk=recipe.pk).exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
class TestInventory(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='Regular User', email_verified_at=timezone.now())
        self.headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.user)}'}
        self.ingredient = Ingredient.objects.create(
            name='Ingredient', unit='kg', photo=media_utils.generate_test_image()
        )
        self.ingredient2 = Ingredient.objects.create(name='Another', unit='kg', photo=media_utils.generate_test_image())

    def tearDown(self):
        media_utils.delete_test_media()

    def put(self, ingredient, amount, **headers):
        url = f'/inventory/{ingredient.pk}/'
        return self.client.put(url, data={'amount': amount}, format='json', **(headers or self.headers))

    def amount(self, ingredient=None):
        entry = UserIngredient.objects.filter(user=self.user, ingredient=ingredient or self.ingredient).first()
        return entry and entry.amount

    def test_add_ingredient(self):
        response: Response = self.put(self.ingredient, 2.5)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['amount'], '2.50')
        self.assertEqual(response.data['ingredient']['id'], self.ingredient.pk)
        self.assertEqual(self.amount(), Decimal('2.5'))

    def test_set_amount(self):
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient, amount=1.0)
        response: Response = self.put(self.ingredient, '1.5')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Sets, not adds: 1.5, not 2.5.
        self.assertEqual(self.amount(), Decimal('1.5'))

    def test_amount_must_be_positive(self):
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient, amount=1.0)
        for amount in (0, -0.5):
            response: Response = self.put(self.ingredient, amount)
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('amount', response.data)
        self.assertEqual(self.amount(), Decimal('1.0'))

    def test_delete(self):
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient, amount=1.0)
        response: Response = self.client.delete(f'/inventory/{self.ingredient.pk}/', format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertIsNone(self.amount())
        response: Response = self.client.delete(f'/inventory/{self.ingredient.pk}/', format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_unknown_ingredient(self):
        response: Response = self.client.put('/inventory/999/', data={'amount': 1}, format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_list_and_retrieve_only_own(self):
        other = User.objects.create(email='other@example.com', name='Other', email_verified_at=timezone.now())
        UserIngredient.objects.create(user=other, ingredient=self.ingredient, amount=3)
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient2, amount=1)
        response: Response = self.client.get('/inventory/', format='json', **self.headers)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['ingredient']['name'], 'Another')
        self.assertEqual(response.data['results'][0]['amount'], '1.00')
        response: Response = self.client.get(f'/inventory/{self.ingredient.pk}/', format='json', **self.headers)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @override_settings(APP_MAX_INVENTORY_ITEMS=1)
    def test_inventory_limit_exceeded(self):
        self.assertEqual(self.put(self.ingredient, 0.5).status_code, status.HTTP_201_CREATED)
        response: Response = self.put(self.ingredient2, 0.5)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data, {'non_field_errors': ['inventory limit exceeded.']})
        self.assertIsNone(self.amount(self.ingredient2))
        # Changing an entry already in the inventory is still allowed at the limit.
        self.assertEqual(self.put(self.ingredient, 2).status_code, status.HTTP_200_OK)

    def test_unauthorized(self):
        response: Response = self.client.put(f'/inventory/{self.ingredient.pk}/', data={'amount': 1}, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        unverified = User.objects.create(email='unverified@example.com', name='Unverified User')
        headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(unverified)}'}
        self.assertEqual(self.put(self.ingredient, 1, **headers).status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(UserIngredient.objects.filter(user=unverified).exists())


@override_settings(STORAGES=media_utils.TEST_STORAGES)
@override_settings(MEDIA_ROOT=media_utils.TEST_MEDIA_ROOT)
@override_settings(APP_ADMIN_CODE='TEST_ADMIN_CODE')
class TestCatalogBehaviour(APITestCase):
    def setUp(self):
        self.user = User.objects.create(email='user@example.com', name='User', email_verified_at=timezone.now())
        self.user_headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(self.user)}'}
        moderator = User.objects.create(
            email='mod@example.com', name='Moderator', moderator=True, email_verified_at=timezone.now()
        )
        self.moderator_headers = {'HTTP_AUTHORIZATION': f'Bearer {security.generate_token(moderator)}'}
        self.category = Category.objects.create(name='Category', photo=media_utils.generate_test_image())
        self.ingredient = Ingredient.objects.create(name='Salt', unit='g', photo=media_utils.generate_test_image())

    def tearDown(self):
        media_utils.delete_test_media()

    def recipe(self, submit_status, user=None):
        recipe = Recipe.objects.create(
            user=user or self.user, name='Recipe', title='Title', prep_time=10, calories=10, submit_status=submit_status
        )
        recipe.categories.add(self.category)
        RecipeIngredient.objects.create(recipe=recipe, ingredient=self.ingredient, amount=1)
        return recipe

    def test_recipe_count_counts_only_published_recipes(self):
        self.recipe(SubmitStatuses.ACCEPTED)
        for submit_status in (SubmitStatuses.UNSUBMITTED, SubmitStatuses.SUBMITTED, SubmitStatuses.DENIED):
            self.recipe(submit_status)
        for url in (f'/categories/{self.category.pk}/', f'/ingredients/{self.ingredient.pk}/'):
            response: Response = self.client.get(url, format='json', **self.user_headers)
            self.assertEqual(response.data['recipe_count'], 1, url)
            # The user's own recipes count whatever their status.
            self.assertEqual(response.data['self_recipe_count'], 4, url)

    def test_moderator_cannot_delete_used_entries_but_admin_can(self):
        self.recipe(SubmitStatuses.ACCEPTED)
        for kind, url in (
            ('category', f'/categories/{self.category.pk}/'),
            ('ingredient', f'/ingredients/{self.ingredient.pk}/'),
        ):
            response: Response = self.client.delete(url, format='json', **self.moderator_headers)
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(response.data['detail'], f'only an admin can delete a {kind} used by published recipes.')
            response = self.client.delete(url, format='json', HTTP_ADMINCODE='TEST_ADMIN_CODE')
            self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Category.objects.exists())
        self.assertFalse(Ingredient.objects.exists())

    def test_full_put_is_not_offered(self):
        response: Response = self.client.put(
            f'/categories/{self.category.pk}/', data={'name': 'New'}, format='json', HTTP_ADMINCODE='TEST_ADMIN_CODE'
        )
        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

    def test_create_returns_the_new_entry(self):
        data = {'name': 'Pepper', 'unit': 'g', 'photo': media_utils.generate_test_image()}
        response: Response = self.client.post('/ingredients/', data=data, format='multipart', **self.moderator_headers)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['name'], 'Pepper')
        self.assertEqual(response.data['recipe_count'], 0)
        self.assertIsNone(response.data['self_amount'])

    def test_create_rejects_non_image_photo(self):
        photo = SimpleUploadedFile('photo.jpg', b'not an image', content_type='image/jpeg')
        data = {'name': 'Fake', 'photo': photo}
        response: Response = self.client.post('/categories/', data=data, format='multipart', **self.moderator_headers)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('photo', response.data)

    def test_favourite_is_idempotent(self):
        url = f'/categories/{self.category.pk}/favourite/'
        for _ in range(2):
            self.assertEqual(self.client.put(url, **self.user_headers).status_code, status.HTTP_204_NO_CONTENT)
        response: Response = self.client.get(f'/categories/{self.category.pk}/', **self.user_headers)
        self.assertTrue(response.data['favoured'])
        for _ in range(2):
            self.assertEqual(self.client.delete(url, **self.user_headers).status_code, status.HTTP_204_NO_CONTENT)
        response = self.client.get(f'/categories/{self.category.pk}/', **self.user_headers)
        self.assertFalse(response.data['favoured'])

    def test_not_owned_filter(self):
        other = Ingredient.objects.create(name='Sugar', unit='g', photo=media_utils.generate_test_image())
        UserIngredient.objects.create(user=self.user, ingredient=self.ingredient, amount=1)
        response: Response = self.client.get('/ingredients/', {'owned': 'false'}, **self.user_headers)
        self.assertEqual([row['id'] for row in response.data['results']], [other.pk])

    def test_list_queries_do_not_grow_with_rows(self):
        def queries(url):
            with CaptureQueriesContext(connection) as context:
                self.assertEqual(self.client.get(url, **self.user_headers).status_code, status.HTTP_200_OK)
            return len(context)

        few = {url: queries(url) for url in ('/categories/', '/ingredients/')}
        for i in range(5):
            category = Category.objects.create(name=f'Category {i}', photo='category/x.jpg')
            category.favoured_by.add(self.user)
            ingredient = Ingredient.objects.create(name=f'Ingredient {i}', unit='g', photo='ingredient/x.jpg')
            UserIngredient.objects.create(user=self.user, ingredient=ingredient, amount=1)
        for url, count in few.items():
            self.assertEqual(queries(url), count, url)
