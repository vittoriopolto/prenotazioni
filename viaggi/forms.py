import io
import re
import uuid
from decimal import Decimal, InvalidOperation

from django import forms
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils.formats import date_format
from PIL import Image, ImageOps

from .models import MAX_NIGHTS, Day, Event, Person, Stay, Trip, next_color

IMAGE_SIZE = (1600, 1600)
MAX_UPLOAD = 15 * 1024 * 1024


def clean_jpeg(upload):
    """Raddrizza, rimpicciolisce e ricodifica: via anche i metadati (GPS)."""
    upload.seek(0)
    with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail(IMAGE_SIZE, Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=84)
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.jpg")


def parse_price(text):
    """Capisce 350, 1.234,50, 12.50 e 1,234.50, con o senza il simbolo dell'euro."""
    text = re.sub(r"[\s€]|eur(o)?", "", text, flags=re.IGNORECASE)
    if "," in text and "." in text:
        thousands = "." if text.rfind(",") > text.rfind(".") else ","
        text = text.replace(thousands, "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    text = text.replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d+)?", text):
        raise InvalidOperation
    return Decimal(text).quantize(Decimal("0.01"))


class EntryForm(forms.ModelForm):
    """Partecipanti, ospiti e tipi: uguali per viaggi ed eventi."""

    no_kind = "Scegli almeno un tipo."
    guests = forms.CharField(label="Ospiti nuovi", required=False, max_length=500, widget=forms.TextInput(
        attrs={"placeholder": "Marco, Giulia", "autocomplete": "off"},
    ))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["participants"]
        field.required = False  # bastano gli ospiti nuovi: si controlla in clean
        if not self.instance.pk:
            self.initial.setdefault("participants", list(Person.objects.filter(has_filter=True)))

    def kind_fields(self):
        return [(kind, self[kind.field]) for kind in self.instance.possible_kinds()]

    def clean_guests(self):
        names = [" ".join(name.split()) for name in self.cleaned_data["guests"].split(",")]
        if any(len(name) > 40 for name in names):
            raise forms.ValidationError("Un nome è troppo lungo: separa gli ospiti con una virgola.")
        return [name for name in names if name]

    def _guests(self):
        """Le persone scritte a mano: chi c'è già non si crea due volte."""
        known = {p.name.casefold(): p for p in Person.objects.all()}
        for name in self.cleaned_data["guests"]:
            if name.casefold() not in known:
                known[name.casefold()] = Person.objects.create(name=name, color=next_color())
            yield known[name.casefold()]

    def clean(self):
        data = super().clean()
        if not data.get("participants") and not data.get("guests") and "guests" not in self.errors:
            self.add_error("participants", "Scegli almeno una persona.")
        if not any(data.get(kind.field) for kind in self.instance.possible_kinds()):
            self.add_error("is_leisure", self.no_kind)
        return data

    @transaction.atomic
    def save(self, commit=True):
        self.cleaned_data["participants"] = {*self.cleaned_data["participants"], *self._guests()}
        return super().save(commit)


class TripForm(EntryForm):
    no_kind = "Scegli viaggio, lavoro o entrambi."
    image = forms.FileField(label="Immagine", required=False)

    class Meta:
        model = Trip
        fields = ["name", "destination", "start", "end", "is_leisure", "is_work", "participants"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Vacanze di maggio", "autocomplete": "off"}),
            "destination": forms.TextInput(attrs={"placeholder": "Scozia", "autocomplete": "off"}),
            "start": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "participants": forms.CheckboxSelectMultiple,
        }

    def clean_image(self):
        upload = self.cleaned_data["image"]
        if not upload:
            return None
        if upload.size > MAX_UPLOAD:
            raise forms.ValidationError("La foto è troppo pesante (massimo 15 MB).")
        try:
            return clean_jpeg(upload)
        except Exception:  # Pillow solleva eccezioni diverse a seconda del file
            raise forms.ValidationError("Questa foto non si riesce a leggere: prova con un JPG o un PNG.")

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end:
            if end < start:
                self.add_error("end", "Il ritorno non può essere prima della partenza.")
            elif (end - start).days > MAX_NIGHTS:
                self.add_error("end", f"Un viaggio può durare al massimo {MAX_NIGHTS} notti.")
        return data

    @transaction.atomic
    def save(self, commit=True):
        old = self.instance.image.name if self.instance.image else None
        new = self.cleaned_data["image"]
        if new:
            self.instance.image = new
        trip = super().save(commit)
        if new and old:
            trip.image.storage.delete(old)
        return trip


class EventForm(EntryForm):
    class Meta:
        model = Event
        fields = ["text", "start", "end", "is_leisure", "is_work", "is_chieri", "participants"]
        widgets = {
            "text": forms.TextInput(attrs={"autocomplete": "off"}),
            "start": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "end": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "participants": forms.CheckboxSelectMultiple,
        }

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end:
            if end < start:
                self.add_error("end", "La fine non può essere prima dell’inizio.")
            elif (end - start).days > 366:
                self.add_error("end", "Un evento può durare al massimo un anno.")
        return data


class DayForm(forms.ModelForm):
    class Meta:
        model = Day
        fields = ["city", "notes"]


class StayForm(forms.ModelForm):
    check_in = forms.TypedChoiceField(label="Dalla notte del")
    link = forms.CharField(label="Link", required=False, widget=forms.TextInput(
        attrs={"inputmode": "url", "placeholder": "Incolla il link di Booking, Airbnb…", "autocomplete": "off"},
    ))
    price = forms.CharField(label="Prezzo totale", required=False, widget=forms.TextInput(
        attrs={"inputmode": "decimal", "placeholder": "350", "autocomplete": "off"},
    ))

    class Meta:
        model = Stay
        fields = ["name", "kind", "kitchen", "check_in", "nights", "link", "address", "price", "notes"]
        widgets = {
            "kind": forms.RadioSelect,
            "name": forms.TextInput(attrs={"autocomplete": "off"}),
            "nights": forms.NumberInput(attrs={"inputmode": "numeric"}),
            "address": forms.TextInput(attrs={"autocomplete": "off"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.trip = trip
        self.fields["kind"].choices = Stay.Kind.choices
        self.fields["check_in"].choices = [
            (d.isoformat(), date_format(d, "l j F").lower()) for d in trip.night_dates
        ]
        self.fields["check_in"].coerce = forms.DateField().to_python
        self.fields["nights"].widget.attrs["max"] = trip.nights
        if self.instance.pk and self.instance.price is not None:
            self.initial["price"] = f"{self.instance.price:.2f}".replace(".", ",").removesuffix(",00")

    def clean_link(self):
        # Le app condividono spesso una frase intera con il link in mezzo.
        text = self.cleaned_data["link"].strip()
        found = re.search(r"https?://\S+", text, flags=re.IGNORECASE)
        try:
            return forms.URLField(required=False, max_length=2000, assume_scheme="https").clean(
                found.group() if found else text
            )
        except forms.ValidationError:
            raise forms.ValidationError("Questo link non sembra valido: copialo di nuovo dal sito.")

    def clean_price(self):
        text = self.cleaned_data["price"].strip()
        if not text:
            return None
        try:
            return parse_price(text)
        except InvalidOperation:
            raise forms.ValidationError("Scrivi solo la cifra, per esempio 350 oppure 349,90.")

    def clean(self):
        data = super().clean()
        check_in, nights = data.get("check_in"), data.get("nights")
        if check_in and nights:
            left = (self.trip.end - check_in).days
            if nights > left:
                self.add_error("nights", "Da quella notte al ritorno ne resta una sola."
                               if left == 1 else f"Da quella notte al ritorno ne restano {left}.")
        return data
