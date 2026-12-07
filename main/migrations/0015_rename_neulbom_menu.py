from django.db import migrations

MENU_URL = "/linkhub/?area=gwangju"


def apply(apps, schema_editor):
    apps.get_model("main", "MenuItem").objects.filter(url=MENU_URL).update(title="늘봄허브공고")


def revert(apps, schema_editor):
    apps.get_model("main", "MenuItem").objects.filter(url=MENU_URL).update(title="모집공고-광주")


class Migration(migrations.Migration):
    dependencies = [("main", "0014_evaluation_menu")]
    operations = [migrations.RunPython(apply, revert)]
