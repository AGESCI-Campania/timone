"""Chi è entrato con Sestante aveva il cognome anche nel nome: «Anna Rossi» + «Rossi»."""

from django.db import migrations


def correggi(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    for utente in User.objects.exclude(last_name="").only("first_name", "last_name"):
        nome, _, resto = utente.first_name.partition(" ")
        if resto == utente.last_name:
            utente.first_name = nome
            utente.save(update_fields=["first_name"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_accessi")]
    operations = [migrations.RunPython(correggi, migrations.RunPython.noop)]
