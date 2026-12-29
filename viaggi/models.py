import re
from collections import namedtuple
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode, urlsplit

from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse
from django.utils.formats import date_format

MAX_NIGHTS = 120
Kind = namedtuple("Kind", "key emoji image label field")
KINDS = (
    Kind("viaggio", "✈️", "", "Viaggio", "is_leisure"),
    Kind("lavoro", "📸", "", "Lavoro", "is_work"),
    Kind("chieri", "", "viaggi/chieri.png", "Chieri", "is_chieri"),
)
SCENES = ("montagne", "mare", "borgo")


def date_range(start, end):
    """12 – 18 maggio 2027, ripetendo mese e anno solo quando cambiano."""
    if start == end:
        return date_format(start, "j F Y").lower()
    if start.year != end.year:
        first = "j F Y"
    elif start.month != end.month:
        first = "j F"
    else:
        first = "j"
    return f"{date_format(start, first)} – {date_format(end, 'j F Y')}".lower()


GUEST_COLORS = ("#c2410c", "#6d28d9", "#0369a1", "#a16207", "#475569", "#15803d", "#b91c1c", "#86198f")


def next_color():
    """Il colore proposto per una persona nuova: il primo che nessuno usa."""
    used = [c.lower() for c in Person.objects.values_list("color", flat=True)]
    return min(GUEST_COLORS, key=used.count)


class Person(models.Model):
    """Chi può partecipare ai viaggi. Si gestisce da /admin."""

    name = models.CharField("Nome", max_length=40, unique=True)
    color = models.CharField(
        "Colore", max_length=7, help_text="Codice HEX, per esempio #1d4ed8",
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}\Z", "Scrivi un colore HEX, per esempio #1d4ed8.")],
    )

    has_filter = models.BooleanField(
        "Spunta nel calendario", default=False,
        help_text="Senza, è un ospite: conta per i costi ma non decide quali viaggi si vedono.",
    )

    class Meta:
        ordering = ["pk"]
        verbose_name = "partecipante"
        verbose_name_plural = "partecipanti"

    def __str__(self):
        return self.name

    @property
    def initial(self):
        return self.name[:1].upper()

    @property
    def text(self):
        """Bianco o scuro, quello che si legge meglio sul colore scelto."""
        channels = [int(self.color[n:n + 2], 16) / 255 for n in (1, 3, 5)]
        red, green, blue = (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels)
        return "#fff" if .2126 * red + .7152 * green + .0722 * blue < .2 else "#17343b"


class Entry(models.Model):
    """Ciò che viaggi ed eventi hanno in comune: i tipi, con le loro spunte."""

    class Meta:
        abstract = True

    @classmethod
    def possible_kinds(cls):
        names = {f.name for f in cls._meta.get_fields()}
        return [k for k in KINDS if k.field in names]

    @property
    def kinds(self):
        return [k for k in self.possible_kinds() if getattr(self, k.field)]

    def is_visible(self, hidden_kinds):
        """Con più tipi basta che uno sia spuntato."""
        return any(k.key not in hidden_kinds for k in self.kinds)


class Trip(Entry):
    # Vuoto solo nei viaggi creati prima che esistesse: lì si vede la destinazione.
    name = models.CharField("Nome", max_length=80)
    destination = models.CharField("Destinazione", max_length=80)
    image = models.ImageField("Immagine", blank=True)
    start = models.DateField("Partenza")
    end = models.DateField("Ritorno")
    # Uno dei due o entrambi: lo controlla il modulo.
    is_leisure = models.BooleanField("Viaggio", default=True)
    is_work = models.BooleanField("Lavoro", default=False)
    participants = models.ManyToManyField(Person, verbose_name="Partecipanti", related_name="trips")
    # Solo nei viaggi creati prima dei partecipanti: quante persone erano.
    people = models.PositiveSmallIntegerField(null=True, editable=False)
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

    def get_absolute_url(self):
        return reverse("trip", args=[self.pk])

    @property
    def headcount(self):
        return len(self.participants.all()) or self.people

    @property
    def who(self):
        """I nomi, o il vecchio numero di persone se nessuno li ha ancora scelti."""
        names = ", ".join(p.name for p in self.participants.all())
        if names or not self.people:
            return names
        return f"{self.people} person{'a' if self.people == 1 else 'e'}"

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


class Event(Entry):
    """Un appuntamento: sta solo nel calendario, non nell'elenco dei viaggi."""

    text = models.CharField("Testo", max_length=120)
    start = models.DateField("Dal")
    end = models.DateField("Al")
    is_leisure = models.BooleanField("Viaggio", default=False)
    is_work = models.BooleanField("Lavoro", default=False)
    is_chieri = models.BooleanField("Chieri", default=False)
    participants = models.ManyToManyField(Person, verbose_name="Partecipanti", related_name="events")
    created_at = models.DateTimeField(auto_now_add=True)

    # Nel box c'è solo il testo.
    place = ""

    class Meta:
        ordering = ["start", "pk"]

    def __str__(self):
        return self.text

    @property
    def title(self):
        return self.text

    def get_absolute_url(self):
        return reverse("event_edit", args=[self.pk])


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
    notes = models.TextField("Note", max_length=2000, blank=True)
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
        if self.price is None or not self.trip.headcount:
            return None
        return (self.price / self.trip.headcount).quantize(Decimal("0.01"), ROUND_HALF_UP)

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
