from django.db import models


class Conditions(models.Model):
    """Daily mean wind and offshore swell off the river mouth, one row per source and day.

    History (ERA5 reanalysis) is what past reports are matched against. Forecast is
    the week ahead, plus the last month so it can be checked against history.
    """
    HISTORY, FORECAST = 'history', 'forecast'
    source = models.CharField(max_length=10, choices=[(HISTORY, 'History (ERA5)'), (FORECAST, 'Forecast')])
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
