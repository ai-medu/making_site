from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('kitprogress', '0009_absence_delay'),
    ]

    operations = [
        migrations.AddField(
            model_name='robotbuild', name='attitude',
            field=models.PositiveSmallIntegerField(blank=True, choices=[(1, '1점'), (2, '2점'), (3, '3점'), (4, '4점'), (5, '5점')], null=True, verbose_name='수업 태도'),
        ),
        migrations.AddField(
            model_name='robotbuild', name='parts_care',
            field=models.PositiveSmallIntegerField(blank=True, choices=[(1, '1점'), (2, '2점'), (3, '3점'), (4, '4점'), (5, '5점')], null=True, verbose_name='부품 관리'),
        ),
        migrations.AddField(
            model_name='robotbuild', name='note',
            field=models.CharField(blank=True, max_length=100, verbose_name='한 줄 메모'),
        ),
    ]
