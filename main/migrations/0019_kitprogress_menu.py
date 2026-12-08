from django.db import migrations

SEATING_URL = "/seating/"
NEW_URL = "/kitprogress/"


def apply(apps, schema_editor):
    MenuItem = apps.get_model("main", "MenuItem")
    seat = MenuItem.objects.filter(url=SEATING_URL, parent__isnull=False).first()
    if not seat or MenuItem.objects.filter(url=NEW_URL).exists():
        return
    order = seat.order
    for m in MenuItem.objects.filter(parent=seat.parent, order__gte=order):
        m.order += 1                    # 자리관리 바로 위에 자리를 만든다
        m.save()
    MenuItem.objects.create(
        title="진도관리", parent=seat.parent, url=NEW_URL, icon_class="bi-list-check",
        order=order, access_level=seat.access_level, is_active=True,
    )


def revert(apps, schema_editor):
    apps.get_model("main", "MenuItem").objects.filter(url=NEW_URL).delete()


class Migration(migrations.Migration):
    dependencies = [("main", "0018_hide_lotto_menu")]
    operations = [migrations.RunPython(apply, revert)]
