from django.db import migrations, models


def dall_ultimo_accesso(apps, schema_editor):
    """Tranne il superutente si entra solo con Sestante, e a ogni accesso si leggono i gruppi."""
    utenti = apps.get_model("accounts", "User").objects.filter(is_superuser=False)
    utenti.update(gruppi_letti_il=models.F("last_login"))


class Migration(migrations.Migration):
    dependencies = [("accounts", "0006_ruolo_tecnico")]

    operations = [
        migrations.AddField(
            model_name="user",
            name="gruppi_letti_il",
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.RunPython(dall_ultimo_accesso, migrations.RunPython.noop, elidable=True),
    ]
