"""N° d'échantillon au format année-numéro sur 4 chiffres : « 26-0246 » → « 2026-0246 ».

Les codes d'aliquots de la biobanque dérivés du n° (« 26-0246 », « 26-0246-2 ») suivent. Réversible.
"""
import re

from django.db import migrations

OLD = re.compile(r"^(\d{2})-(\d{4,})$")
NEW = re.compile(r"^20(\d{2})-(\d{4,})$")
ITEM = re.compile(r"^(\d{2,4}-\d{4,})(-\d+)?$")


def rename(apps, pattern, convert):
    Sample = apps.get_model("core", "Sample")
    Item = apps.get_model("biobank", "BiobankItem")
    mapping = {}
    for pk, code in Sample.objects.values_list("pk", "code"):
        if pattern.match(code or ""):
            new = convert(code)
            mapping[code] = new
            Sample.objects.filter(pk=pk).update(code=new)
    if not mapping:
        return
    for pk, code in Item.objects.exclude(sample=None).values_list("pk", "code"):
        m = ITEM.match(code or "")
        if m and m[1] in mapping:   # aliquot « 26-0246 » ou « 26-0246-2 »
            Item.objects.filter(pk=pk).update(code=mapping[m[1]] + (m[2] or ""))


def forward(apps, schema_editor):
    rename(apps, OLD, lambda c: f"20{c}")


def backward(apps, schema_editor):
    rename(apps, NEW, lambda c: c[2:])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0033_alter_sample_tb_site"),
        ("biobank", "0004_inventaires_tracabilite"),
    ]

    operations = [migrations.RunPython(forward, backward)]
