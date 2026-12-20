from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('weather', '0009_alter_siteweather_swell_marginal_and_more')]
    operations = [
        migrations.AddField(
            model_name='siteweather', name='refresh_started',
            field=models.DateTimeField(null=True, editable=False),
        ),
    ]
