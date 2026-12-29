import django
from django.conf import settings

settings.configure(ALLOWED_HOSTS=["testserver"], SECRET_KEY="test-only")
django.setup()
