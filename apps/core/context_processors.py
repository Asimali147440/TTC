from apps.core.permissions import CAPABILITIES, can, role_of


def access(request):
    """`access.<capability>` booleans for templates, e.g. {% if access.export_data %}."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"access": {}, "user_role": None}
    return {"access": {name: can(user, name) for name in CAPABILITIES}, "user_role": role_of(user)}


def site(request):
    from django.conf import settings

    return {"EMAIL_CONFIGURED": settings.EMAIL_CONFIGURED}
