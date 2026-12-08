from django.db import migrations


def set_active(value):
    def run(apps, schema_editor):
        apps.get_model("main", "MenuItem").objects.filter(url="/lotto/").update(is_active=value)
    return run


class Migration(migrations.Migration):
    dependencies = [("main", "0017_open_recruit_menus")]

    operations = [migrations.RunPython(set_active(False), set_active(True))]
