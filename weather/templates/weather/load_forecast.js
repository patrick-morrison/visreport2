// Retry a transient network or server failure once, never a missing outlook.
async function forecastResponse(url, options) {
    try {
        const response = await fetch(url, options);
        if (response.status < 500) return response;
    } catch (error) {
        if (error.name === 'AbortError') throw error;
    }
    await new Promise(resolve => setTimeout(resolve, 1500));
    return fetch(url, options);
}

async function loadForecast(url, signal) {
    const response = await forecastResponse(url + '?chart=1', {cache: 'no-store', signal});
    if (!response.ok) throw new Error('Forecast unavailable');
    const cachedAt = response.headers.get('X-Forecast-Cached-At');
    let status = '';
    if (cachedAt) {
        const timestamp = new Date(cachedAt);
        if (!Number.isFinite(timestamp.getTime())) throw new Error('Unknown forecast age');
        status =
            'Weather update delayed. Showing a saved forecast retrieved ' +
            timestamp.toLocaleString('en-AU', {timeZone: 'Australia/Perth'}) +
            ' Perth time. Check current conditions before diving.';
    }
    return parseForecast(await response.text(), status, Boolean(cachedAt));
}

function parseForecast(csv, status = '', cached = false) {
    // csvParse constructs a function dynamically. Parse rows under a strict CSP.
    const [fields, ...rows] = d3.csvParseRows(csv);
    if (!rows.length || !fields.includes('time')) throw new Error('Empty forecast');
    const data = rows.map(row => Object.fromEntries(fields.map((field, i) => [field, row[i]])));
    return {data, status, cached};
}

function forecastUnavailable(error) {
    if (error.name === 'AbortError') return;
    document.getElementById('weather-section').hidden = true;
}
