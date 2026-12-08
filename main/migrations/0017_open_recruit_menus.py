from django.db import migrations

URLS = ["/recruit/dispatch/", "/linkhub/?area=gwangju", "/linkhub/?area=jeonnam"]


def open_to_all(apps, schema_editor):
    apps.get_model("main", "MenuItem").objects.filter(url__in=URLS).update(access_level="all")


def teachers_only(apps, schema_editor):
    apps.get_model("main", "MenuItem").objects.filter(url__in=URLS).update(access_level="teacher")


class Migration(migrations.Migration):
    dependencies = [("main", "0016_telegrambot_telegramlink_notification")]

    operations = [migrations.RunPython(open_to_all, teachers_only)]
