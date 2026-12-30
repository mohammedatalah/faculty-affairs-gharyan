import threading

_local = threading.local()


def get_current_user():
    return getattr(_local, "user", None)


class CurrentUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _local.user = getattr(request, "user", None)
        try:
            return self.get_response(request)
        finally:
            _local.user = None


OFFICE_USERNAME = "office"


def office_user():
    """The account every session runs as. The system has no sign-in: it is served on
    127.0.0.1 only, so only people sitting at the PC can open it."""
    from .models import User
    user = (User.objects.filter(is_active=True, role="manager").order_by("-is_superuser", "pk").first()
            or User.objects.filter(is_active=True, is_superuser=True).order_by("pk").first())
    if user is None:
        user = User(username=OFFICE_USERNAME, first_name="مكتب شؤون أعضاء هيئة التدريس",
                    role="manager", is_staff=True, is_superuser=True)
        user.set_unusable_password()
        user.save()
    return user


class AutoLoginMiddleware:
    """Signs every request in as the office account (no username or password)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.contrib.auth import login
        if not request.user.is_authenticated:
            user = office_user()
            user.backend = "django.contrib.auth.backends.ModelBackend"
            login(request, user)
        return self.get_response(request)
