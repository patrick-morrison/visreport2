async function loadForecast(url, signal) {
    const response = await fetch(url + '?chart=1', {cache: 'no-store', signal});
    if (!response.ok) throw new Error('Forecast unavailable');
    const cachedAt = response.headers.get('X-Forecast-Cached-At');
    if (cachedAt) {
        const timestamp = new Date(cachedAt);
        if (!Number.isFinite(timestamp.getTime())) throw new Error('Unknown forecast age');
        document.getElementById('forecast-status').textContent =
            'Weather update delayed. Showing a saved forecast retrieved ' +
            timestamp.toLocaleString('en-AU', {timeZone: 'Australia/Perth'}) +
            ' Perth time. Check current conditions before diving.';
    }
    // csvParse constructs a function dynamically. Parse rows under a strict CSP.
    const [fields, ...rows] = d3.csvParseRows(await response.text());
    if (!rows.length || !fields.includes('time')) throw new Error('Empty forecast');
    const data = rows.map(row => Object.fromEntries(fields.map((field, i) => [field, row[i]])));
    return {data, cached: Boolean(cachedAt)};
}

function forecastUnavailable(error) {
    if (error.name === 'AbortError') return;
    document.getElementById('weather-section').hidden = true;
}
