from datetime import timedelta

from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers


def photo(photo: UploadedFile):
    if photo is not None:
        try:
            with Image.open(photo) as img:
                img.verify()
        except UnidentifiedImageError:
            raise serializers.ValidationError('photo file is not an image.') from None
    return photo


def order_by(data: list[str], options: list[str]):
    new_options = set(options + [f'-{option}' for option in options])
    for param in data:
        if param not in new_options:
            raise serializers.ValidationError('invalid ordering parameters.')
    return data


def serializer(ser: serializers.Serializer):
    ser.is_valid(raise_exception=True)
    return ser


def is_limited(user, type, limit):
    start_date = timezone.now() - timedelta(hours=limit[1])
    return type.objects.filter(user=user, created_at__gte=start_date).count() >= limit[0]
