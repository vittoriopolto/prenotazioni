from django.db import migrations, models


def split(apps, schema_editor):
    """Chi aveva già scritto un luogo: la vecchia destinazione era il nome."""
    for trip in apps.get_model("viaggi", "Trip").objects.exclude(place=""):
        trip.name, trip.destination = trip.destination, trip.place
        trip.save(update_fields=["name", "destination"])


class Migration(migrations.Migration):

    dependencies = [
        ("viaggi", "0004_trip_place"),
    ]

    operations = [
        migrations.AddField(
            model_name="trip",
            name="name",
            field=models.CharField(default="", max_length=80, verbose_name="Nome"),
            preserve_default=False,
        ),
        migrations.RunPython(split, migrations.RunPython.noop),
        migrations.RemoveField(model_name="trip", name="place"),
    ]
