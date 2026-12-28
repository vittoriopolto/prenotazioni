import io
import tempfile
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .forms import parse_price
from .calendario import build_calendar, build_items
from .models import Day, Event, Stay, Trip, build_plan


def make_trip(**kwargs):
    return Trip.objects.create(**{
        "destination": "Scozia", "start": date(2027, 5, 12), "end": date(2027, 5, 18), "people": 4, **kwargs,
    })


def make_stay(trip, day=12, **kwargs):
    return Stay.objects.create(trip=trip, **{"name": "Casa", "check_in": date(2027, 5, day), **kwargs})


class RuleTests(SimpleTestCase):
    def test_price(self):
        for text, value in {
            "350": "350", "1.234,50": "1234.50", "12.50": "12.50", "1.234": "1234",
            "1,234.50": "1234.50", "€ 99,9": "99.90", "350 euro": "350", "1.234.567": "1234567",
        }.items():
            self.assertEqual(parse_price(text), Decimal(value), text)
        for text in ("", "gratis", "-5", "1,2,3"):
            with self.assertRaises(InvalidOperation):
                parse_price(text)

    def test_site(self):
        for link, site in {
            "https://www.booking.com/hotel/gb/x.it.html": "booking",
            "https://booking.com/Share-abc": "booking",
            "https://www.airbnb.it/rooms/1": "airbnb",
            "https://airbnb.co.uk/rooms/1": "airbnb",
            "https://abnb.me/xyz": "airbnb",
            "https://notbooking.com/": "altro",
            "https://airbnb.it.example.com/": "altro",
            "https://hotel.example/?u=booking.com": "altro",
        }.items():
            self.assertEqual(Stay(link=link).site, site, link)

    def test_dates(self):
        self.assertEqual(Trip(start=date(2027, 5, 12), end=date(2027, 5, 18)).dates, "12 – 18 maggio 2027")
        self.assertEqual(Trip(start=date(2027, 5, 30), end=date(2027, 6, 2)).dates, "30 maggio – 2 giugno 2027")
        self.assertEqual(Trip(start=date(2027, 12, 30), end=date(2028, 1, 2)).dates,
                         "30 dicembre 2027 – 2 gennaio 2028")


class PlanTests(TestCase):
    def test_nights_and_bookings(self):
        trip = make_trip()
        make_stay(trip, 12, nights=3, price=300, booked=True)
        make_stay(trip, 15, price=80)
        plan = build_plan(trip)
        self.assertEqual([d.date.day for d in plan.days if d.is_night], [12, 13, 14, 15, 16, 17])
        self.assertEqual(len(plan.days), 7)
        self.assertEqual([d.day for d in plan.missing], [15, 16, 17])
        self.assertEqual(plan.total, 300)
        self.assertEqual(trip.booked_nights, 3)
        self.assertEqual(plan.booked[0].price_per_person, Decimal("75.00"))
        self.assertEqual([len(d.continuing) for d in plan.days], [0, 1, 1, 0, 0, 0, 0])

    def test_shorter_trip_keeps_everything(self):
        trip = make_trip()
        Day.objects.create(trip=trip, date=date(2027, 5, 17), notes="Museo")
        make_stay(trip, 12, booked=True)
        make_stay(trip, 17, booked=True)
        trip.start, trip.end = date(2027, 5, 13), date(2027, 5, 16)
        trip.save()
        plan = build_plan(trip)
        self.assertEqual(len(plan.outside), 2)
        self.assertEqual(len(plan.missing), 3)
        self.assertEqual(self.client.get(reverse("trip", args=[trip.pk])).status_code, 200)
        self.assertTrue(Day.objects.filter(notes="Museo").exists())


class ViewTests(TestCase):
    def test_create_trip(self):
        data = {"name": "Giro in auto", "destination": "Scozia", "start": "2027-05-12", "end": "2027-05-18", "people": 4}
        response = self.client.post(reverse("trip_new"), data)
        trip = Trip.objects.get()
        self.assertRedirects(response, reverse("trip", args=[trip.pk]))
        self.assertContains(self.client.get("/"), "12 – 18 maggio 2027")
        self.assertContains(self.client.get("/"), "Giro in auto")
        response = self.client.post(reverse("trip_new"), {**data, "end": "2027-05-12"})
        self.assertContains(response, "Il ritorno deve essere dopo la partenza.")
        self.assertContains(self.client.get(reverse("trip_edit", args=[trip.pk])), 'value="2027-05-12"')

    def test_day_saves_only_the_field_sent(self):
        trip = make_trip()
        url = reverse("day_save", args=[trip.pk, date(2027, 5, 12)])
        headers = {"X-Requested-With": "fetch"}
        self.assertEqual(self.client.post(url, {"city": "Edimburgo"}, headers=headers).status_code, 204)
        self.assertEqual(self.client.post(url, {"notes": "Castello"}, headers=headers).status_code, 204)
        day = Day.objects.get()
        self.assertEqual((day.city, day.notes), ("Edimburgo", "Castello"))
        outside = reverse("day_save", args=[trip.pk, date(2027, 5, 19)])
        self.assertEqual(self.client.post(outside, {"city": "X"}).status_code, 404)
        self.assertEqual(self.client.get(f"/viaggi/{trip.pk}/notti/2027-02-31/nuova/").status_code, 404)

    def test_stay(self):
        trip = make_trip()
        for day in (12, 13):
            Day.objects.create(trip=trip, date=date(2027, 5, day), city="Edimburgo")
        url = reverse("stay_new", args=[trip.pk, date(2027, 5, 12)])
        self.assertEqual(self.client.get(url).context["form"]["nights"].value(), 2)
        data = {
            "name": "Loft", "kind": "apt", "kitchen": "on", "check_in": "2027-05-12", "nights": 2,
            "link": "Guarda qui: https://www.airbnb.it/rooms/42?x=1", "price": "1.234,50",
        }
        self.assertEqual(self.client.post(url, data).status_code, 302)
        stay = Stay.objects.get()
        self.assertEqual((stay.link, stay.price), ("https://www.airbnb.it/rooms/42?x=1", Decimal("1234.50")))
        page = self.client.get(reverse("trip", args=[trip.pk]))
        self.assertContains(page, "1.234,50 €")
        self.assertContains(page, "308,63 € a persona")
        self.assertContains(page, "#i-airbnb")

        edit = reverse("stay_edit", args=[stay.pk])
        self.assertContains(self.client.get(edit), 'value="1234,50"')
        self.assertContains(self.client.post(edit, {**data, "nights": 7}), "ne restano 6")
        self.assertContains(self.client.post(edit, {**data, "link": "javascript:alert(1)"}), "non sembra valido")

        for _ in range(2):
            self.client.post(reverse("stay_book", args=[stay.pk]), {"booked": "1"})
        stay.refresh_from_db()
        self.assertTrue(stay.booked)
        self.client.post(reverse("stay_book", args=[stay.pk]), {"booked": "0"})
        stay.refresh_from_db()
        self.assertFalse(stay.booked)
        self.client.post(reverse("stay_delete", args=[stay.pk]))
        self.assertFalse(Stay.objects.exists())

    def test_address_and_maps(self):
        trip = make_trip()
        Day.objects.create(trip=trip, date=date(2027, 5, 12), city="Edimburgo")
        hotel = make_stay(trip, name="Bed & Co", link="https://www.booking.com/hotel/gb/x.html", booked=True)
        page = reverse("trip", args=[trip.pk])
        response = self.client.get(page)
        self.assertContains(response, "query=Bed+%26+Co%2C+Edimburgo%2C+Scozia")
        self.assertContains(response, "Cerca in Google Maps", count=2)

        hotel.link = "https://www.airbnb.it/rooms/42"
        hotel.save()
        self.assertNotContains(self.client.get(page), "google.com/maps")

        self.client.post(reverse("stay_edit", args=[hotel.pk]), {
            "name": "Loft", "kind": "apt", "check_in": "2027-05-12", "nights": 1,
            "link": hotel.link, "address": "1 Royal Mile, Edinburgh",
        })
        response = self.client.get(page)
        self.assertContains(response, "query=1+Royal+Mile%2C+Edinburgh")
        self.assertContains(response, "Apri in Google Maps", count=2)

    def test_image(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=Path(folder)):
            raw = io.BytesIO()
            Image.new("RGB", (3000, 1000), "teal").save(raw, "PNG")
            data = {"name": "Estate", "destination": "Mare", "start": "2027-07-01", "end": "2027-07-03", "people": 2}

            def upload(content):
                return {**data, "image": SimpleUploadedFile("a.png", content)}

            self.client.post(reverse("trip_new"), upload(raw.getvalue()))
            trip = Trip.objects.get()
            first = trip.image.name
            self.assertEqual(trip.image.width, 1600)
            response = self.client.get(reverse("photo", args=[first]))
            self.assertEqual(response.status_code, 200)
            response.close()
            url = reverse("trip_edit", args=[trip.pk])
            self.assertContains(self.client.post(url, upload(b"no")), "non si riesce a leggere")
            self.client.post(url, upload(raw.getvalue()))
            self.assertEqual(len(list(Path(folder).iterdir())), 1)
            self.client.post(reverse("trip_delete", args=[trip.pk]))
            self.assertEqual(list(Path(folder).iterdir()), [])


class CalendarTests(TestCase):
    today = date(2026, 12, 28)

    def months(self, **kwargs):
        items = build_items(Trip.objects.all(), Event.objects.all())
        return build_calendar(items, self.today, **kwargs)

    def test_trips_and_events_together(self):
        make_trip(name="Giro in auto")
        make_trip(start=date(2027, 9, 1), end=date(2027, 9, 2))
        Event.objects.create(name="Fiera", place="Milano", start=date(2027, 5, 18), end=date(2027, 5, 19))
        months, hidden_past = self.months()
        self.assertEqual((len(months), hidden_past), (13, False))
        may = months[5]
        self.assertEqual([(b.item.name, b.item.place, b.row) for b in may.boxes],
                         [("Giro in auto", "Scozia", 2), ("Fiera", "Milano", 3)])
        # Un viaggio salvato prima che ci fosse il nome.
        self.assertEqual([(b.item.name, b.item.place) for b in months[9].boxes], [("Scozia", "")])
        self.assertNotEqual(may.boxes[0].item.background, may.boxes[1].item.background)
        busy = [c.date.day for c in may.cells if "pieno" in c.classes]
        self.assertEqual(busy, list(range(12, 20)))
        self.assertIn("doppio", may.cells[17].classes)

    def test_box_again_in_the_next_month(self):
        Event.objects.create(name="Baita", start=date(2026, 12, 30), end=date(2027, 1, 2))
        months, _ = self.months()
        self.assertEqual([[b.row for b in m.boxes] for m in months[:3]], [[4], [0], []])

    def test_more_overlapping_than_colors(self):
        for n in range(9):
            Event.objects.create(name=str(n), start=date(2027, 1, 5), end=date(2027, 1, 6))
        colors = [i.background for i in build_items([], Event.objects.all())]
        self.assertEqual((len(colors), len(set(colors[:7]))), (9, 7))

    def test_past_and_wrong_years(self):
        Event.objects.create(name="Prima", start=date(2026, 10, 3), end=date(2026, 10, 3))
        Event.objects.create(name="Errore", start=date(9999, 12, 30), end=date(9999, 12, 31))
        months, hidden_past = self.months()
        self.assertTrue(hidden_past)
        self.assertEqual((months[0].first, len(months)), (date(2026, 12, 1), 61))
        months, hidden_past = self.months(with_past=True)
        self.assertEqual((months[0].first, hidden_past), (date(2026, 10, 1), False))

    def test_add_edit_delete(self):
        page = self.client.get(reverse("event_new") + "?dal=2099-05-08")
        self.assertContains(page, 'value="2099-05-08"', count=2)
        self.assertEqual(self.client.get(reverse("event_new") + "?dal=2099-02-31").status_code, 200)
        data = {"name": "Terme", "place": "Bormio", "start": "2099-05-08", "end": "2099-05-07"}
        self.assertContains(self.client.post(reverse("event_new"), data), "prima dell’inizio")
        response = self.client.post(reverse("event_new"), {**data, "end": "2099-05-08"})
        self.assertRedirects(response, reverse("calendar") + "#m-2099-05")
        event = Event.objects.get()
        self.client.post(reverse("event_edit", args=[event.pk]), {**data, "end": "2099-05-09"})
        event.refresh_from_db()
        self.assertEqual(event.end, date(2099, 5, 9))
        self.assertContains(self.client.post(reverse("event_delete", args=[event.pk]), follow=True), "Terme: impegno eliminato.")
        self.assertFalse(Event.objects.exists())


@override_settings(PRENOTAZIONI_PASSWORD="viaT")
class PasswordTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_everything_is_closed(self):
        trip = make_trip()
        page = reverse("trip", args=[trip.pk])
        self.assertRedirects(self.client.get("/"), "/entra/")
        self.assertRedirects(self.client.get(page), f"/entra/?next=%2Fviaggi%2F{trip.pk}%2F")
        self.assertRedirects(self.client.get("/foto/x.jpg"), "/entra/?next=%2Ffoto%2Fx.jpg")
        self.client.post(reverse("trip_delete", args=[trip.pk]))
        self.assertTrue(Trip.objects.exists())

        self.assertContains(self.client.post("/entra/", {"password": "viat"}), "Password sbagliata")
        self.assertRedirects(self.client.post("/entra/", {"password": "viaT", "next": page}), page)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_no_redirect_to_other_sites(self):
        response = self.client.post("/entra/", {"password": "viaT", "next": "https://example.com/"})
        self.assertRedirects(response, "/")

    def test_too_many_errors(self):
        for _ in range(20):
            self.client.post("/entra/", {"password": "no"})
        self.assertContains(self.client.post("/entra/", {"password": "viaT"}), "Troppi tentativi")
