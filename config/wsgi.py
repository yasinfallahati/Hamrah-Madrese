import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()


def _bootstrap():
    """On Vercel cold start: apply migrations and ensure the deputy user exists."""
    if not os.getenv("VERCEL"):
        return
    try:
        from django.core.management import call_command

        call_command("migrate", interactive=False, verbosity=0)
        username = os.getenv("DEPUTY_USERNAME", "moaven")
        password = os.getenv("DEPUTY_PASSWORD", "")
        if password:
            from django.contrib.auth.models import User

            user = User.objects.filter(username=username).first()
            if user is None:
                User.objects.create_superuser(username=username, email="", password=password)
            elif os.getenv("DEPUTY_PASSWORD_SYNC", "1") == "1" and not user.check_password(password):
                user.set_password(password)
                user.save(update_fields=["password"])
    except Exception as exc:  # never block serving
        print("bootstrap error:", exc)


_bootstrap()
app = application
