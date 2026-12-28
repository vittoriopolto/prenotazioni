import re
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from .accesso import is_open, try_password
from .calendario import build_calendar, build_items
from .forms import DayForm, EventForm, StayForm, TripForm
from .models import Day, Event, Stay, Trip, build_plan


def _to_night(trip, date):
    """Torna alla pagina del viaggio, sulla notte appena toccata."""
    date = min(max(date, trip.start), trip.end)
    return redirect(f"{reverse('trip', args=[trip.pk])}#g-{date.isoformat()}")


@require_GET
def home(request):
    today = timezone.localdate()
    trips = list(Trip.objects.prefetch_related("stays"))
    return render(request, "viaggi/home.html", {
        "upcoming": [t for t in trips if t.end >= today],
        "past": [t for t in reversed(trips) if t.end < today],
    })


@require_GET
def trip(request, pk):
    trip = get_object_or_404(Trip.objects.prefetch_related("days", "stays"), pk=pk)
    plan = build_plan(trip)
    return render(request, "viaggi/viaggio.html", {
        "trip": trip,
        "plan": plan,
        "per_person": plan.total / trip.people,
        "unpriced": any(s.price is None for s in plan.booked),
    })


def trip_edit(request, pk=None):
    trip = get_object_or_404(Trip, pk=pk) if pk else None
    form = TripForm(request.POST or None, request.FILES or None, instance=trip)
    if request.method == "POST" and form.is_valid():
        return redirect("trip", pk=form.save().pk)
    # Con un errore l'istanza ha già i valori sbagliati del modulo: il titolo usa quelli veri.
    name = Trip.objects.values_list("destination", flat=True).get(pk=pk) if pk else ""
    return render(request, "viaggi/viaggio_form.html", {"form": form, "trip": trip, "name": name})


@require_POST
def trip_delete(request, pk):
    trip = get_object_or_404(Trip, pk=pk)
    if trip.image:
        trip.image.delete(save=False)
    trip.delete()
    messages.success(request, f"{trip.destination}: viaggio eliminato.")
    return redirect("home")


@require_POST
@transaction.atomic
def day_save(request, pk, date):
    trip = get_object_or_404(Trip, pk=pk)
    if not trip.start <= date <= trip.end:
        raise Http404
    day = Day.objects.filter(trip=trip, date=date).first() or Day(trip=trip, date=date)
    # Arriva solo il campo toccato: l'altro resta com'è, anche se lo sta scrivendo un altro.
    current = {"city": day.city, "notes": day.notes}
    form = DayForm({k: request.POST.get(k, v) for k, v in current.items()}, instance=day)
    if not form.is_valid():
        return HttpResponse("Testo troppo lungo.", status=400)
    form.save()
    if request.headers.get("X-Requested-With") == "fetch":
        return HttpResponse(status=204)
    return _to_night(trip, date)


def _same_city_nights(trip, date):
    """Quante notti di fila, da questa, si dorme nella stessa città."""
    cities = dict(trip.days.values_list("date", "city"))
    city = cities.get(date, "").strip().casefold()
    nights = 1
    while city and date + timedelta(days=nights) < trip.end:
        if cities.get(date + timedelta(days=nights), "").strip().casefold() != city:
            break
        nights += 1
    return nights


def _stay_form(request, trip, stay, initial=None):
    form = StayForm(request.POST or None, instance=stay, initial=initial, trip=trip)
    if request.method == "POST" and form.is_valid():
        return _to_night(trip, form.save().check_in)
    return render(request, "viaggi/proposta_form.html", {"form": form, "trip": trip, "stay": stay})


def stay_new(request, pk, date):
    trip = get_object_or_404(Trip, pk=pk)
    if not trip.start <= date < trip.end:
        raise Http404
    initial = {"check_in": date.isoformat(), "nights": _same_city_nights(trip, date)}
    return _stay_form(request, trip, Stay(trip=trip), initial)


def stay_edit(request, pk):
    stay = get_object_or_404(Stay.objects.select_related("trip"), pk=pk)
    return _stay_form(request, stay.trip, stay, {"check_in": stay.check_in.isoformat()})


@require_POST
def stay_book(request, pk):
    stay = get_object_or_404(Stay.objects.select_related("trip"), pk=pk)
    # Il valore arriva dal tasto: un doppio tocco non annulla la prenotazione.
    stay.booked = request.POST.get("booked") == "1"
    stay.save(update_fields=["booked"])
    return _to_night(stay.trip, stay.check_in)


@require_POST
def stay_delete(request, pk):
    stay = get_object_or_404(Stay.objects.select_related("trip"), pk=pk)
    stay.delete()
    return _to_night(stay.trip, stay.check_in)


@require_GET
def calendar(request):
    items = build_items(Trip.objects.all(), Event.objects.all())
    months, hidden_past = build_calendar(items, timezone.localdate(), with_past="tutti" in request.GET)
    return render(request, "viaggi/calendario.html", {"months": months, "hidden_past": hidden_past})


def _to_month(date):
    """Torna al calendario, sul mese dell'impegno appena toccato."""
    today = timezone.localdate()
    past = "?tutti=1" if (date.year, date.month) < (today.year, today.month) else ""
    return redirect(f"{reverse('calendar')}{past}#m-{date:%Y-%m}")


def event_edit(request, pk=None):
    event = get_object_or_404(Event, pk=pk) if pk else None
    try:
        day = parse_date(request.GET.get("dal", ""))
    except ValueError:  # formato giusto ma giorno inesistente
        day = None
    initial = {"start": day, "end": day} if day and not event else None
    form = EventForm(request.POST or None, instance=event, initial=initial)
    if request.method == "POST" and form.is_valid():
        return _to_month(form.save().start)
    return render(request, "viaggi/impegno_form.html", {"form": form, "event": event})


@require_POST
def event_delete(request, pk):
    event = get_object_or_404(Event, pk=pk)
    event.delete()
    messages.success(request, f"{event.name}: impegno eliminato.")
    return _to_month(event.start)


@require_GET
def photo(request, name):
    path = settings.MEDIA_ROOT / name
    if not re.fullmatch(r"[0-9a-f]{32}\.jpg", name) or not path.exists():
        raise Http404
    response = FileResponse(path.open("rb"), content_type="image/jpeg")
    # Ogni foto nuova ha un nome nuovo, quindi il browser può tenerla in cache.
    response["Cache-Control"] = "private, max-age=31536000, immutable"
    return response


def login(request):
    target = request.POST.get("next") or request.GET.get("next") or "/"
    if not url_has_allowed_host_and_scheme(target, allowed_hosts=None):
        target = "/"
    if is_open(request):
        return redirect(target)
    error = None
    if request.method == "POST":
        outcome = try_password(request, request.POST.get("password", ""))
        if outcome:
            return redirect(target)
        error = ("Password sbagliata, riprova." if outcome is False
                 else "Troppi tentativi: riprova tra dieci minuti.")
    return render(request, "viaggi/entra.html", {"error": error, "next": target})


@require_GET
def manifest(request):
    return JsonResponse({
        "name": "Prenotazioni",
        "short_name": "Prenotazioni",
        "lang": "it",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#ffffff",
        "icons": [
            {"src": static(f"viaggi/icon-{s}.png"), "sizes": f"{s}x{s}", "type": "image/png",
             "purpose": "any maskable"}
            for s in (192, 512)
        ],
    }, content_type="application/manifest+json")
