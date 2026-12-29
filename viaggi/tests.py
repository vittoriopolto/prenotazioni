import io
import tempfile
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .forms import parse_price
from .calendario import build_calendar, build_items
from .models import Day, Event, Person, Stay, Trip, build_plan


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
        data = {"name": "Giro in auto", "destination": "Scozia", "start": "2027-05-12", "end": "2027-05-18", "is_leisure": "on", "participants": [1, 3]}
        response = self.client.post(reverse("trip_new"), data)
        trip = Trip.objects.get()
        self.assertRedirects(response, reverse("trip", args=[trip.pk]))
        self.assertContains(self.client.get("/"), "12 – 18 maggio 2027")
        self.assertContains(self.client.get("/"), "Giro in auto")
        self.assertContains(self.client.get("/"), "Gomi, Vitto")
        response = self.client.post(reverse("trip_new"), {**data, "end": "2027-05-11"})
        self.assertContains(response, "Il ritorno non può essere prima della partenza.")
        self.assertContains(self.client.post(reverse("trip_new"), {**data, "participants": []}), "Scegli almeno una")
        self.assertContains(self.client.get(reverse("trip_edit", args=[trip.pk])), 'value="2027-05-12"')

    def test_guests_from_the_trip_form(self):
        data = {"name": "Mare", "destination": "Elba", "start": "2027-07-01", "end": "2027-07-03", "is_work": "on"}
        self.client.post(reverse("trip_new"), {**data, "participants": [1], "guests": " Marco,  giulia , MARCO, gomi,"})
        trip = Trip.objects.get()
        self.assertEqual((trip.who, trip.headcount), ("Gomi, Marco, giulia", 3))
        marco, giulia = Person.objects.filter(has_filter=False)
        self.assertNotEqual(marco.color, giulia.color)
        make_stay(trip, check_in=date(2027, 7, 1), price=Decimal(300))
        self.assertContains(self.client.get(reverse("trip", args=[trip.pk])), "100 € a persona")
        # Bastano gli ospiti; nei viaggi nuovi non sono già spuntati.
        self.client.post(reverse("trip_edit", args=[trip.pk]), {**data, "guests": "Marco"})
        self.assertEqual(Trip.objects.get().who, "Marco")
        self.assertContains(self.client.get(reverse("trip_new")), " checked", count=4)
        page = self.client.post(reverse("trip_edit", args=[trip.pk]), {**data, "guests": "x" * 41})
        self.assertContains(page, "troppo lungo")
        self.assertEqual(Person.objects.count(), 5)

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

    def test_notes(self):
        trip = make_trip()
        stay = make_stay(trip)
        page = reverse("trip", args=[trip.pk])
        self.assertNotContains(self.client.get(page), "Nota:")
        self.client.post(reverse("stay_edit", args=[stay.pk]), {
            "name": "Casa", "kind": "apt", "check_in": "2027-05-12", "nights": 1,
            "address": "1 Royal Mile", "notes": "Chiavi <al bar>",
        })
        html = self.client.get(page).content.decode()
        self.assertIn("<b>Nota:</b> Chiavi &lt;al bar&gt;", html)
        self.assertLess(html.index("Appartamento</span>"), html.index("Nota:"))
        self.assertLess(html.index("Nota:"), html.index("1 Royal Mile</span>"))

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
            data = {"name": "Estate", "destination": "Mare", "start": "2027-07-01", "end": "2027-07-03", "is_leisure": "on", "participants": [1]}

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
        return build_calendar(build_items(Trip.objects.all()), self.today, **kwargs)

    def test_boxes_and_cells(self):
        make_trip(name="Giro in auto")
        make_trip(start=date(2027, 9, 1), end=date(2027, 9, 2))
        make_trip(name="Fiera", destination="Milano", start=date(2027, 5, 18), end=date(2027, 5, 19))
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
        make_trip(start=date(2026, 12, 30), end=date(2027, 1, 2))
        months, _ = self.months()
        self.assertEqual([[b.row for b in m.boxes] for m in months[:3]], [[4], [0], []])

    def test_more_overlapping_than_colors(self):
        for _ in range(9):
            make_trip()
        colors = [i.background for i in build_items(Trip.objects.all())]
        self.assertEqual((len(colors), len(set(colors[:7]))), (9, 7))

    def test_past_and_wrong_years(self):
        make_trip(start=date(2026, 10, 3), end=date(2026, 10, 3))
        make_trip(start=date(9999, 12, 30), end=date(9999, 12, 31))
        months, hidden_past = self.months()
        self.assertTrue(hidden_past)
        self.assertEqual((months[0].first, len(months)), (date(2026, 12, 1), 61))
        months, hidden_past = self.months(with_past=True)
        self.assertEqual((months[0].first, hidden_past), (date(2026, 10, 1), False))

    def test_one_chosen_person_is_enough(self):
        gomi, ale, vitto = Person.objects.all()
        self.assertEqual([p.name for p in (gomi, ale, vitto)], ["Gomi", "Ale", "Vitto"])
        guest = Person.objects.create(name="Marco", color="#c2410c")
        start = timezone.localdate() + timedelta(days=5)
        for name, people in {
            "Tre": [gomi, ale, vitto], "Due": [ale, vitto], "Uno": [vitto],
            "Ospite": [vitto, guest], "Gomi": [gomi], "Nessuno": [],
        }.items():
            make_trip(name=name, start=start, end=start).participants.set(people)

        def shown(*people):
            page = self.client.get(reverse("calendar"), {"filtro": 1, "chi": [p.pk for p in people]})
            self.assertEqual(page.context["people"], [gomi, ale, vitto])
            return {b.item.name for m in page.context["months"] for b in m.boxes}

        everything = {"Tre", "Due", "Uno", "Ospite", "Gomi", "Nessuno"}
        self.assertEqual(shown(), set())
        self.assertEqual(shown(vitto), {"Tre", "Due", "Uno", "Ospite"})
        self.assertEqual(shown(ale), {"Tre", "Due"})
        self.assertEqual(shown(ale, gomi), {"Tre", "Due", "Gomi"})
        self.assertEqual(shown(vitto, ale, gomi), everything)
        page = self.client.get(reverse("calendar"))
        self.assertEqual({b.item.name for m in page.context["months"] for b in m.boxes}, everything)
        self.assertContains(page, 'name="chi" value="1" checked')

    def test_one_day_trip_from_a_free_day(self):
        page = self.client.get(reverse("trip_new") + "?dal=2099-05-08")
        self.assertContains(page, 'value="2099-05-08"', count=2)
        self.assertContains(page, " checked", count=4)
        self.assertEqual(self.client.get(reverse("trip_new") + "?dal=2099-02-31").status_code, 200)
        page = self.client.post(reverse("trip_new"), {
            "name": "Terme", "destination": "Bormio", "start": "2099-05-08", "end": "2099-05-08", "is_leisure": "on", "participants": [2],
        }, follow=True)
        self.assertContains(page, "8 maggio 2099")
        self.assertNotContains(page, "Prenotati")
        self.assertNotContains(self.client.get("/"), "notti")


class KindTests(TestCase):
    def shown(self):
        listed = self.client.get(reverse("home")).context
        months = self.client.get(reverse("calendar")).context["months"]
        names = {t.name for t in listed["upcoming"] + listed["past"]}
        self.assertEqual(names, {b.item.name for m in months for b in m.boxes})
        return names

    def save(self, *kinds, **extra):
        return self.client.post(reverse("kinds_save"), {"tipo": kinds, "offerti": ["viaggio", "lavoro"], **extra})

    def test_hidden_kinds_stay_hidden(self):
        day = timezone.localdate() + timedelta(days=3)
        for name, leisure, work in (("Svago", True, False), ("Set", False, True), ("Misto", True, True)):
            make_trip(name=name, start=day, end=day, is_leisure=leisure, is_work=work)
        self.assertEqual(self.shown(), {"Svago", "Set", "Misto"})
        self.assertRedirects(self.save("viaggio", next="/calendario/?tutti=1"), "/calendario/?tutti=1")
        self.assertGreater(self.client.cookies["tipi_nascosti"]["max-age"], 60 * 60 * 24 * 365)
        self.assertEqual(self.shown(), {"Svago", "Misto"})
        self.save("lavoro")
        self.assertEqual(self.shown(), {"Set", "Misto"})
        form = self.client.get(reverse("trip_new")).context["form"]
        self.assertEqual((form["is_leisure"].value(), form["is_work"].value()), (False, True))
        self.save()
        self.assertEqual(self.shown(), set())
        self.assertContains(self.client.get("/"), "Controlla le spunte")
        self.save("viaggio", "lavoro")
        self.assertEqual(len(self.shown()), 3)
        self.assertRedirects(self.save(next="https://example.com/"), "/")

    def test_a_kind_is_needed(self):
        data = {"name": "X", "destination": "Y", "start": "2027-07-01", "end": "2027-07-01", "participants": [1]}
        self.assertContains(self.client.post(reverse("trip_new"), data), "viaggio, lavoro o entrambi")


class EventTests(TestCase):
    def test_event_only_in_the_calendar(self):
        day = timezone.localdate() + timedelta(days=4)
        data = {"text": "Partita in casa", "start": day, "end": day, "participants": [3], "guests": "Marco"}
        page = self.client.get(f"{reverse('event_new')}?dal={day}")
        self.assertContains(page, f'value="{day}"', count=2)
        self.assertContains(page, " checked", count=3)
        self.assertContains(self.client.post(reverse("event_new"), data), "Scegli almeno un tipo")
        self.assertContains(self.client.post(reverse("event_new"), {**data, "is_chieri": "on", "end": day - timedelta(days=1)}),
                            "prima dell’inizio")
        response = self.client.post(reverse("event_new"), {**data, "is_chieri": "on"})
        self.assertRedirects(response, f"{reverse('calendar')}#m-{day:%Y-%m}")
        event = Event.objects.get()
        self.assertEqual([p.name for p in event.participants.all()], ["Vitto", "Marco"])
        self.assertNotContains(self.client.get("/"), "Partita in casa")
        self.assertNotContains(self.client.get("/"), "chieri.png")

        calendar = reverse("calendar")
        self.assertContains(self.client.get(calendar), "Partita in casa")
        self.assertNotContains(self.client.get(calendar + "?filtro=1&chi=1"), "Partita in casa")
        everything = ["viaggio", "lavoro", "chieri"]
        self.client.post(reverse("kinds_save"), {"offerti": everything, "tipo": everything[:2]})
        self.assertNotContains(self.client.get(calendar), "Partita in casa")
        # L'elenco dei viaggi ha solo due spunte e non tocca la terza.
        self.client.post(reverse("kinds_save"), {"offerti": everything[:2], "tipo": ["viaggio"]})
        self.assertEqual(self.client.get(calendar).context["hidden_kinds"], {"lavoro", "chieri"})
        edit = reverse("event_edit", args=[event.pk])
        self.assertContains(self.client.post(edit, {**data, "is_chieri": "on"}, follow=True), "Non lo vedi")
        self.client.post(reverse("event_delete", args=[event.pk]))
        self.assertFalse(Event.objects.exists())


class PersonTests(TestCase):
    def test_admin_without_account(self):
        add = reverse("admin:viaggi_person_add")
        self.assertContains(self.client.post(add, {"name": "Lu", "color": "rosso"}), "Scrivi un colore HEX")
        self.assertRedirects(self.client.post(add, {"name": "Lu", "color": "#FFE066"}), reverse("admin:viaggi_person_changelist"))
        person = Person.objects.get(name="Lu")
        self.assertEqual((person.initial, person.text), ("L", "#17343b"))
        change = reverse("admin:viaggi_person_change", args=[person.pk])
        self.client.post(change, {"name": "Lu", "color": "#000000"})
        person.refresh_from_db()
        self.assertEqual(person.text, "#fff")
        trip = make_trip()
        trip.participants.add(person)
        self.client.post(reverse("admin:viaggi_person_delete", args=[person.pk]), {"post": "yes"})
        self.assertEqual((Person.objects.count(), Trip.objects.count()), (3, 1))


class OldDataTests(TransactionTestCase):
    def test_events_become_trips(self):
        executor = MigrationExecutor(connection)
        executor.migrate([("viaggi", "0005_trip_name")])
        old = executor.loader.project_state([("viaggi", "0005_trip_name")]).apps
        day = date(2027, 6, 5)
        old.get_model("viaggi", "Trip").objects.create(destination="Scozia", start=day, end=day, people=4)
        old.get_model("viaggi", "Event").objects.create(name="Comunione", place="Bergamo", start=day, end=day)
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        trips = Trip.objects.order_by("pk")
        self.assertEqual([(t.title, t.place, t.who) for t in trips],
                         [("Scozia", "", "4 persone"), ("Comunione", "Bergamo", "")])


@override_settings(PRENOTAZIONI_PASSWORD="viaT")
class PasswordTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_everything_is_closed(self):
        trip = make_trip()
        page = reverse("trip", args=[trip.pk])
        self.assertRedirects(self.client.get("/"), "/entra/")
        self.assertRedirects(self.client.get("/admin/"), "/entra/?next=%2Fadmin%2F")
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
