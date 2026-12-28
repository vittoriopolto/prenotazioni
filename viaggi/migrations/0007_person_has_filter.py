from django.db import migrations, models


def forward(apps, schema_editor):
    # Gomi, Ale e Vitto: le prime tre righe, create dalla migrazione 0006.
    apps.get_model("viaggi", "Person").objects.filter(pk__lte=3).update(has_filter=True)


class Migration(migrations.Migration):

    dependencies = [
        ("viaggi", "0006_participants"),
    ]

    operations = [
        migrations.AddField(
            model_name="person",
            name="has_filter",
            field=models.BooleanField(
                default=False, verbose_name="Spunta nel calendario",
                help_text="Senza, è un ospite: conta per i costi ma non decide quali viaggi si vedono.",
            ),
        ),
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
