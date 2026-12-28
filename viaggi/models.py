import re
from collections import namedtuple
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode, urlsplit

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.formats import date_format

MAX_NIGHTS = 120
SCENES = ("montagne", "mare", "borgo")


def date_range(start, end):
    """12 – 18 maggio 2027, ripetendo mese e anno solo quando cambiano."""
    if start.year != end.year:
        first = "j F Y"
    elif start.month != end.month:
        first = "j F"
    else:
        first = "j"
    return f"{date_format(start, first)} – {date_format(end, 'j F Y')}".lower()


class Trip(models.Model):
    # Vuoto solo nei viaggi creati prima che esistesse: lì si vede la destinazione.
    name = models.CharField("Nome", max_length=80)
    destination = models.CharField("Destinazione", max_length=80)
    image = models.ImageField("Immagine", blank=True)
    start = models.DateField("Partenza")
    end = models.DateField("Ritorno")
    people = models.PositiveSmallIntegerField(
        "Persone", default=2, validators=[MinValueValidator(1), MaxValueValidator(50)],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start", "pk"]

    def __str__(self):
        return self.title

    @property
    def title(self):
        return self.name or self.destination

    @property
    def place(self):
        """La destinazione, se non fa già da titolo."""
        return self.destination if self.name else ""

    @property
    def nights(self):
        return (self.end - self.start).days

    @property
    def dates(self):
        return date_range(self.start, self.end)

    @property
    def scene(self):
        """Il disegno usato finché non c'è una foto."""
        return f"viaggi/{SCENES[self.pk % len(SCENES)]}.svg"

    @property
    def night_dates(self):
        return [self.start + timedelta(days=n) for n in range(self.nights)]

    @property
    def booked_nights(self):
        """Quante notti del viaggio hanno almeno un alloggio prenotato."""
        booked = [s for s in self.stays.all() if s.booked]
        return sum(any(s.covers(d) for s in booked) for d in self.night_dates)


class Day(models.Model):
    """Città e programma di un giorno. La riga nasce quando si scrive qualcosa.

    Accorciando il viaggio i giorni in più restano salvati: se le date tornano
    quelle di prima, ricompaiono con i loro appunti.
    """

    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="days")
    date = models.DateField()
    city = models.CharField("Città", max_length=80, blank=True)
    notes = models.TextField("Programma", max_length=5000, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["trip", "date"], name="un_giorno_per_data")]


class Stay(models.Model):
    """Una proposta di alloggio, per una o più notti di fila."""

    class Kind(models.TextChoices):
        HOTEL = "hotel", "Hotel"
        APARTMENT = "apt", "Appartamento"

    trip = models.ForeignKey(Trip, on_delete=models.CASCADE, related_name="stays")
    check_in = models.DateField("Dalla notte del")
    nights = models.PositiveSmallIntegerField(
        "Notti", default=1, validators=[MinValueValidator(1), MaxValueValidator(MAX_NIGHTS)],
    )
    name = models.CharField("Nome", max_length=120)
    kind = models.CharField("Tipologia", max_length=8, choices=Kind.choices, default=Kind.HOTEL)
    kitchen = models.BooleanField("Ha la cucina", default=False)
    address = models.CharField("Indirizzo", max_length=250, blank=True)
    link = models.URLField("Link", max_length=2000, blank=True)
    price = models.DecimalField(
        "Prezzo totale", max_digits=9, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    booked = models.BooleanField("Prenotato", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["check_in", "-booked", "price", "pk"]

    def __str__(self):
        return self.name

    @property
    def check_out(self):
        return self.check_in + timedelta(days=self.nights)

    @property
    def dates(self):
        return date_range(self.check_in, self.check_out)

    @property
    def price_per_person(self):
        if self.price is None:
            return None
        return (self.price / self.trip.people).quantize(Decimal("0.01"), ROUND_HALF_UP)

    @property
    def host(self):
        try:
            host = urlsplit(self.link).hostname or ""
        except ValueError:
            return ""
        return host.removeprefix("www.")

    @property
    def site(self):
        """booking, airbnb oppure altro, dedotto dal dominio del link."""
        if re.search(r"(^|\.)booking\.com$", self.host):
            return "booking"
        if re.search(r"(^|\.)(airbnb\.(com?\.)?[a-z]{2,3}|abnb\.me)$", self.host):
            return "airbnb"
        return "altro"

    @property
    def site_name(self):
        return {"booking": "Booking.com", "airbnb": "Airbnb"}.get(self.site, self.host)

    # Città della prima notte: la mette build_plan, serve solo a cercare sulla mappa.
    city = ""

    @property
    def maps_url(self):
        """Google Maps sull'indirizzo o, se manca, una ricerca per nome e città.

        Gli annunci Airbnb non stanno sulla mappa con il loro nome: senza
        indirizzo la ricerca porterebbe in un posto sbagliato.
        """
        if self.address:
            query = self.address
        elif self.site == "airbnb":
            return ""
        else:
            query = ", ".join(filter(None, [self.name, self.city, self.trip.destination]))
        return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": query})

    def covers(self, date):
        return self.check_in <= date < self.check_out


class Event(models.Model):
    """Un impegno nel calendario: solo cosa, dove e quando."""

    name = models.CharField("Nome", max_length=80)
    place = models.CharField("Luogo", max_length=80, blank=True)
    start = models.DateField("Dal")
    end = models.DateField("Al")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start", "end", "pk"]

    def __str__(self):
        return self.name


DayPlan = namedtuple("DayPlan", "number date next city notes is_night booked options continuing")
Plan = namedtuple("Plan", "days booked missing total outside cities")


def build_plan(trip):
    """Tutto ciò che serve alla pagina del viaggio, giorno per giorno."""
    written = {d.date: d for d in trip.days.all()}
    stays = list(trip.stays.all())
    for stay in stays:
        stay.trip = trip
        if stay.check_in in written:
            stay.city = written[stay.check_in].city
    days = []
    for n in range(trip.nights + 1):
        date = trip.start + timedelta(days=n)
        day = written.get(date)
        is_night = date < trip.end
        tonight = [s for s in stays if s.covers(date)] if is_night else []
        # Chi inizia prima della partenza (date cambiate) si vede dalla prima notte.
        starting = [s for s in tonight if max(s.check_in, trip.start) == date]
        booked = [s for s in starting if s.booked]
        days.append(DayPlan(
            number=n + 1, date=date, next=date + timedelta(days=1),
            city=day.city if day else "", notes=day.notes if day else "",
            is_night=is_night,
            booked=booked,
            options=[s for s in starting if not s.booked],
            continuing=[s for s in tonight if s not in starting],
        ))
    booked = [s for s in stays if s.booked]
    return Plan(
        days=days,
        booked=booked,
        missing=[d for d in trip.night_dates if not any(s.covers(d) for s in booked)],
        total=sum((s.price for s in booked if s.price is not None), Decimal(0)),
        outside=[s for s in stays if s.check_in < trip.start or s.check_out > trip.end],
        cities=sorted({d.city for d in written.values() if d.city}),
    )
