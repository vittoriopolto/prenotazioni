import django.core.validators
from django.db import migrations, models

PEOPLE = [("Gomi", "#0f766e"), ("Ale", "#be185d"), ("Vitto", "#1d4ed8")]


def forward(apps, schema_editor):
    Person, Trip, Event = (apps.get_model("viaggi", name) for name in ("Person", "Trip", "Event"))
    for name, color in PEOPLE:
        Person.objects.create(name=name, color=color)
    # Gli impegni diventano viaggi: esiste una cosa sola.
    for event in Event.objects.order_by("pk"):
        Trip.objects.create(name=event.name, destination=event.place, start=event.start, end=event.end, people=None)


class Migration(migrations.Migration):

    dependencies = [
        ("viaggi", "0005_trip_name"),
    ]

    operations = [
        migrations.CreateModel(
            name="Person",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=40, unique=True, verbose_name="Nome")),
                ("color", models.CharField(
                    help_text="Codice HEX, per esempio #1d4ed8", max_length=7,
                    validators=[django.core.validators.RegexValidator(
                        "^#[0-9a-fA-F]{6}\\Z", "Scrivi un colore HEX, per esempio #1d4ed8.")],
                    verbose_name="Colore",
                )),
            ],
            options={"verbose_name": "partecipante", "verbose_name_plural": "partecipanti", "ordering": ["pk"]},
        ),
        migrations.AlterField(
            model_name="trip",
            name="people",
            field=models.PositiveSmallIntegerField(editable=False, null=True),
        ),
        migrations.AddField(
            model_name="trip",
            name="participants",
            field=models.ManyToManyField(related_name="trips", to="viaggi.person", verbose_name="Partecipanti"),
        ),
        migrations.RunPython(forward, migrations.RunPython.noop),
        migrations.DeleteModel(name="Event"),
    ]
