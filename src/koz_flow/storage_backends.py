from django.conf import settings
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible
from botocore.config import Config


@deconstructible
class PrivateMediaStorage(Storage):
    """Keep sensitive uploads local in development and private on S3 when enabled."""

    def __init__(self):
        if settings.AWS_S3_ENABLED:
            from storages.backends.s3 import S3Storage

            self._backend = S3Storage(
                bucket_name=settings.AWS_PRIVATE_MEDIA_BUCKET_NAME,
                region_name=settings.AWS_STORAGE_REGION,
                endpoint_url=(
                    f"https://s3.{settings.AWS_STORAGE_REGION}.amazonaws.com"
                ),
                client_config=Config(s3={"addressing_style": "virtual"}),
                default_acl=None,
                querystring_auth=True,
                querystring_expire=300,
                file_overwrite=False,
            )
        else:
            self._backend = FileSystemStorage(
                location=settings.MEDIA_ROOT,
                base_url=settings.MEDIA_URL,
            )

    def _open(self, name, mode="rb"):
        return self._backend.open(name, mode)

    def _save(self, name, content):
        return self._backend.save(name, content)

    def delete(self, name):
        return self._backend.delete(name)

    def exists(self, name):
        return self._backend.exists(name)

    def listdir(self, path):
        return self._backend.listdir(path)

    def size(self, name):
        return self._backend.size(name)

    def url(self, name):
        return self._backend.url(name)

    def path(self, name):
        return self._backend.path(name)

    def get_accessed_time(self, name):
        return self._backend.get_accessed_time(name)

    def get_created_time(self, name):
        return self._backend.get_created_time(name)

    def get_modified_time(self, name):
        return self._backend.get_modified_time(name)
