from django.db import models


class Conditions(models.Model):
    """Daily mean wind and offshore swell off the river mouth, one row per source and day.

    History (ERA5 reanalysis) is what past reports are matched against. Forecast is
    the week ahead, plus the last month so it can be checked against history. The WillyWeather
    archive keeps North Mole's WillyWeather forecast for each day, so it can be calibrated against
    ERA5 and used in place of the Open-Meteo forecast.
    """
    HISTORY, FORECAST, WILLYWEATHER = 'history', 'forecast', 'willyweather'
    source = models.CharField(max_length=12, choices=[(HISTORY, 'History (ERA5)'), (FORECAST, 'Forecast (Open-Meteo)'),
                                                      (WILLYWEATHER, 'WillyWeather archive')])
    date = models.DateField()
    wind = models.FloatField(help_text='Daily mean east-west wind, m/s. Negative is easterly (offshore).')
    swell = models.FloatField(help_text='Daily mean offshore wave height, m.')
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['date']
        verbose_name_plural = 'conditions'
        constraints = [models.UniqueConstraint(fields=['source', 'date'], name='one_row_per_source_and_day')]

    def __str__(self):
        return f'{self.date} {self.source}: wind {self.wind:+.1f} m/s, swell {self.swell:.1f} m'


class Switch(models.Model):
    """One tickbox in the admin that shows or hides the visibility outlook on every page at once."""
    show_outlook = models.BooleanField(default=True, help_text='Untick to hide the visibility outlook everywhere, '
                                       'from the next page load. Data keeps being collected.')

    class Meta:
        verbose_name = verbose_name_plural = 'outlook switch'

    def __str__(self):
        return 'Visibility outlook: ' + ('shown' if self.show_outlook else 'hidden')

    @classmethod
    def is_on(cls):
        row = cls.objects.first()
        return row is None or row.show_outlook
