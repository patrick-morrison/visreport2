function showGuideDays(hours, conditions) {
    const times = document.getElementById('best_times');
    // Forecast hours and the guide date use Perth time.
    const periods = d3.groups(hours.filter(d => d.time >= "{% now 'Y-m-d H:00:00' %}"), d => d.weekday)
        .filter(([, rows]) => d3.mean(rows, d => d.total_score) < 1);
    const good = periods.map(([name]) => name);
    if (good.length) {
        const rows = periods.flatMap(([, hours]) => hours);
        const swell = d3.max(rows, d => +d.swell);
        // “Under” needs a strict upper bound, even at the peak hour.
        const swellLimit = (Math.floor(swell * 10) + 1) / 10;
        const wind = d3.max(rows, d => +d.wind);
        const sea = rows.every(d => +d.swell_score === 0) && swell <= 1.2
            ? 'Low swell' : 'Swell under ' + swellLimit + ' m';
        const easterly = rows.every(d => ['ENE', 'E', 'ESE'].includes(d.wind_dir_text));
        const breeze = wind <= 10
            ? (easterly ? 'light easterlies' : 'light winds')
            : (easterly ? 'easterlies' : 'winds') + ' up to ' + Math.ceil(wind) + ' kt';
        const summary = document.createElement('small');
        summary.className = 'text-muted';
        summary.textContent = sea + ' and ' + breeze + ' on:';
        times.append(summary);
    } else {
        if (conditions) {
            const hint = document.createElement('small');
            hint.className = 'd-block text-muted';
            hint.textContent = conditions;
            times.append(hint);
        }
        times.append('No clear window this week.');
    }
    for (const [day, names] of d3.group(good, name => name.split(' ')[0])) {
        const row = document.createElement('div');
        const label = document.createElement('b');
        label.textContent = day;
        const parts = names.map(name => name.slice(day.length + 1));
        const text = parts.length === 2 ? parts.join(' and ') : parts.join(', ');
        row.append(label, text.charAt(0).toUpperCase() + text.slice(1));
        times.append(row);
    }
}

(() => {
    const {sites, selection, tabs, forecasts} = JSON.parse(document.getElementById('guide-options').textContent);
    const find = id => document.getElementById(id);
    const open = find('find-toggle'), picker = find('guide-picker'), slot = find('guide-slot');
    const input = find('guide-search'), results = find('guide-matches'), date = find('guide-date');
    const form = find('guide-save');
    const labels = {MET: 'Mettams Pool', CMT: 'Omeo Shipwreck'};
    const name = code => labels[code] || sites[code].name;
    const today = date.textContent;
    let active;
    const guestKey = 'visreport-guest-tabs';
    if (!form) {
        const saved = (preference(guestKey) || '').split(',');
        if (saved.length <= 3 && saved.every(id => Object.hasOwn(sites, id))) {
            tabs.splice(0, tabs.length, ...saved);
        }
    }

    function closePicker() {
        picker.hidden = true;
        open.setAttribute('aria-expanded', 'false');
    }

    function urls(code) {
        return [
            defaultForecast.weather.replace('/met/', '/' + sites[code].weather + '/'),
            defaultForecast.outlook.replace('/MET.json', '/' + code + '.json')
        ];
    }

    function choose(code) {
        closePicker();
        preference('visreport-guide', code);
        date.textContent = today;
        if (!form) {
            const original = ['MET', 'CMT', 'add'][tabs.indexOf(code)];
            const saving = code !== original || selection?.site === code;
            const target = '/guide?save=' + (code === original ? 'add' : original) + '.' + code;
            const query = saving ? '?next=' + encodeURIComponent(target) : '';
            find('account-access').href = "{% url 'login' %}" + query;
            if (saving) {
                const link = document.createElement('a');
                link.href = find('account-access').href;
                link.textContent = 'Log in to save this site';
                date.replaceChildren(link);
            }
            find('account-signup').href = "{% url 'signup' %}" + query;
        }

        const bar = open.parentNode;
        bar.classList.toggle('three', tabs.length === 3);
        bar.querySelectorAll('[aria-pressed]').forEach(tab => tab.remove());
        for (const id of tabs) {
            const tab = document.createElement('button');
            tab.type = 'button';
            tab.textContent = tabs.length === 3 && labels[id] ? name(id).split(' ')[0] : name(id);
            tab.title = name(id);
            tab.setAttribute('aria-label', name(id));
            tab.setAttribute('aria-pressed', id === code);
            tab.onclick = () => {
                if (id === active && !find('weather-section').hidden) return;
                if (id === active) active = null;
                choose(id);
                bar.querySelector('[aria-pressed=true]').focus({preventScroll:true});
            };
            bar.insertBefore(tab, open);
        }
        if (active === code) return;
        active = code;
        drawWeather(code, ...urls(code), sites[code].conditions).then(() => {
            if (active === code) warmTabs();
        });
    }

    function warmTabs() {
        for (const other of tabs) {
            if (other === active) continue;
            const [weather, outlook] = urls(other);
            forecastFor(weather, loadForecast);
            {% if has_outlook %}forecastFor(outlook, loadOutlook);{% endif %}
        }
    }

    const choices = results.querySelectorAll('button');
    function search() {
        const query = input.value.trim().toLowerCase();
        for (const option of choices) {
            const id = option.value;
            const terms = [id, name(id), sites[id].name].join(' ').toLowerCase();
            option.hidden = tabs.includes(id) || !terms.includes(query);
        }
        find('guide-empty').hidden = !!results.querySelector('button:not([hidden])');
        results.scrollTop = 0;
    }
    results.onclick = event => {
        const option = event.target.closest('button');
        if (!option) return;
        saveSite(option.value, Number(slot.value));
        open.focus({preventScroll:true});
    };

    open.onclick = () => {
        if (!picker.hidden) return closePicker();
        slot.replaceChildren();
        if (tabs.length < 3) slot.add(new Option('Add a site', tabs.length));
        tabs.forEach((id, i) => slot.add(new Option('Replace ' + name(id), i)));
        if (tabs.length === 3) slot.value = Math.max(0, tabs.indexOf(active));
        picker.hidden = false;
        open.setAttribute('aria-expanded', 'true');
        input.value = '';
        input.focus();
        search();
    };
    input.oninput = search;
    input.onkeydown = event => {
        if (event.key !== 'Enter' && event.key !== 'ArrowDown') return;
        event.preventDefault();
        const first = results.querySelector('button:not([hidden])');
        if (event.key === 'Enter') first?.click();
        else first?.focus();
    };
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !picker.hidden) {
            closePicker();
            open.focus();
        }
    });
    document.addEventListener('click', event => {
        if (!event.target.closest('#guide-controls')) closePicker();
    });

    async function saveSite(code, position) {
        closePicker();
        if (!form) {
            tabs[position] = code;
            preference(guestKey, tabs.join(','));
            choose(code);
            return;
        }
        const data = new FormData(form);
        const pending = '/guide?save=' + (tabs[position] || 'add') + '.' + code;
        data.set('next', pending);
        find('guide-controls').inert = true;
        try {
            const response = await fetch("{% url 'guide' %}", {method:'POST', body:data, keepalive:true});
            if (response.status === 401) {
                location.assign("{% url 'login' %}?next=" + encodeURIComponent(pending));
                return;
            }
            if (!response.ok) throw new Error();
            tabs.splice(0, tabs.length, ...(await response.json()).tabs);
            choose(code);
        } catch {
            date.textContent = 'Couldn’t save. Try again.';
        } finally {
            find('guide-controls').inert = false;
        }
    }

    // Seed only fresh saved tabs, using the same rows as the weather endpoint.
    for (const [id, csv] of Object.entries(forecasts)) {
        forecastFor(urls(id)[0], async () => parseForecast(csv));
    }
    const last = preference('visreport-guide');
    const initial = tabs.includes(last) ? last : tabs[0];
    if (selection && Object.hasOwn(sites, selection.site) && !tabs.includes(selection.site)) {
        if (!form && tabs.length < 3) return saveSite(selection.site, tabs.length);
        choose(initial);
        date.textContent = 'Choose a tab to replace';
        open.click();
        slot.value = String(tabs.length - 1);
        input.value = selection.site;
        search();
    } else {
        choose(selection && tabs.includes(selection.site) ? selection.site : initial);

    }
})();
