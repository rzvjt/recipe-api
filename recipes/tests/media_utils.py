import shutil
from io import BytesIO
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

TEST_MEDIA_ROOT = Path(__file__).resolve().parent.parent.parent / 'test_media/'
TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


def generate_test_image(color: tuple = (0, 0, 0)):
    image = Image.new('RGB', (100, 100), color=color)
    byte_arr = BytesIO()
    image.save(byte_arr, format='JPEG')
    byte_arr.seek(0)
    return SimpleUploadedFile('photo.jpg', byte_arr.read(), content_type='image/jpeg')


def delete_test_media():
    if TEST_MEDIA_ROOT.exists() and TEST_MEDIA_ROOT.is_dir():
        shutil.rmtree(TEST_MEDIA_ROOT)
