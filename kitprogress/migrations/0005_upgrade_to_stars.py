from django.db import migrations

# 조금(1)→별 2, 많이(2)→별 4, 창작(3)→별 5
STARS = {3: 5, 2: 4, 1: 2}


def forward(apps, schema_editor):
    RobotBuild = apps.get_model('kitprogress', 'RobotBuild')
    for old, new in STARS.items():  # 큰 값부터 옮겨야 두 번 바뀌지 않는다
        RobotBuild.objects.filter(upgrade=old).update(upgrade=new)


class Migration(migrations.Migration):
    dependencies = [('kitprogress', '0004_kitimage')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
