"""Password unica, al posto degli account, per tenere fuori chi trova il link."""
import hashlib
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.crypto import constant_time_compare

MAX_ERRORS = 20
WINDOW = 10 * 60
OPEN_PATHS = ("/entra/", "/manifest.webmanifest")


def _fingerprint():
    # Cambiando la password i vecchi accessi decadono.
    return hashlib.sha256(
        f"{settings.SECRET_KEY}:{settings.PRENOTAZIONI_PASSWORD}".encode()
    ).hexdigest()


def is_open(request):
    return not settings.PRENOTAZIONI_PASSWORD or constant_time_compare(
        request.session.get("accesso", ""), _fingerprint()
    )


def try_password(request, password):
    """True se entra, False se è sbagliata, None se ci sono stati troppi errori."""
    cache.add("password-errors", 0, WINDOW)
    if cache.get("password-errors", 0) >= MAX_ERRORS:
        return None
    if not constant_time_compare(password.strip(), settings.PRENOTAZIONI_PASSWORD):
        try:
            cache.incr("password-errors")
        except ValueError:
            cache.set("password-errors", 1, WINDOW)
        return False
    request.session.cycle_key()
    request.session["accesso"] = _fingerprint()
    return True


class PasswordMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path in OPEN_PATHS or is_open(request):
            return self.get_response(request)
        url = reverse("login")
        if request.method == "GET" and request.path != "/":
            url += "?" + urlencode({"next": request.get_full_path()})
        return redirect(url)
