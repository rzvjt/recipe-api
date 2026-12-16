import hashlib

from django.db import migrations, models


def hash_code(code):
    return hashlib.sha256(code.encode()).hexdigest()


def forwards(apps, schema_editor):
    """
    Verified used to mean "no pending verification code" (vcode is None), so those users are marked
    verified as of sign-up. Pending plaintext codes are hashed so links already emailed keep working.
    """
    User = apps.get_model('recipes', 'User')
    for user in User.objects.all():
        if user.vcode is None:
            user.email_verified_at = user.created_at
        else:
            user.verification_code_hash = hash_code(user.vcode)
            user.verification_code_expires_at = user.vcode_expiry
        if user.pcode is not None:
            user.reset_code_hash = hash_code(user.pcode)
            user.reset_code_expires_at = user.pcode_expiry
        user.save(
            update_fields=[
                'email_verified_at',
                'verification_code_hash',
                'verification_code_expires_at',
                'reset_code_hash',
                'reset_code_expires_at',
            ]
        )


def backwards(apps, schema_editor):
    """Hashes cannot be reversed: pending codes are dropped and unverified users get a placeholder code."""
    User = apps.get_model('recipes', 'User')
    for user in User.objects.all():
        user.vcode = None if user.email_verified_at else 'reissue-required'
        user.vcode_expiry = None if user.email_verified_at else user.verification_code_expires_at
        user.pcode = None
        user.pcode_expiry = None
        user.save(update_fields=['vcode', 'vcode_expiry', 'pcode', 'pcode_expiry'])


class Migration(migrations.Migration):
    dependencies = [
        ('recipes', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='email_verified_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='verification_code_hash',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='user',
            name='verification_code_expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='reset_code_hash',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='user',
            name='reset_code_expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(forwards, backwards),
        migrations.RemoveField(
            model_name='user',
            name='vcode',
        ),
        migrations.RemoveField(
            model_name='user',
            name='vcode_expiry',
        ),
        migrations.RemoveField(
            model_name='user',
            name='pcode',
        ),
        migrations.RemoveField(
            model_name='user',
            name='pcode_expiry',
        ),
    ]
