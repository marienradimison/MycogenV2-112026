from django.db import migrations

SOURCES = {"ENVIRONMENT": "BUILDING", "SAFETY": "BUILDING", "DOCUMENT": "FORM"}


def forwards(apps, schema_editor):
    """Anciennes catégories → sources du formulaire MYC-FIC 001/02 ; « Action immédiate : oui » si elle est décrite."""
    NonConformity = apps.get_model("quality", "NonConformity")
    for old, new in SOURCES.items():
        NonConformity.objects.filter(category=old).update(category=new)
    NonConformity.objects.filter(category="RESULT").update(category="OTHER", source_other="Résultat / compte rendu")
    NonConformity.objects.filter(category="OTHER", source_other="").update(source_other="Non précisée")
    NonConformity.objects.exclude(immediate_action="").update(immediate_taken=True)


class Migration(migrations.Migration):

    dependencies = [("quality", "0006_formulaire_non_conformite")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
