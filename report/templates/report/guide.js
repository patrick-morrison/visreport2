function showGuideDays(hours) {
    const times = document.getElementById('best_times');
    const periods = d3.rollups(hours, rows => d3.mean(rows, d => d.total_score), d => d.weekday);
    const good = periods.filter(([, score]) => score < 1).map(([name]) => name);
    if (!good.length) times.textContent = 'No clear window this week.';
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
    const {sites, selection, tabs} = JSON.parse(document.getElementById('guide-options').textContent);
    const find = id => document.getElementById(id);
    const open = find('find-toggle'), picker = find('guide-picker'), slot = find('guide-slot');
    const input = find('guide-search'), results = find('guide-matches'), date = find('guide-date');
    const form = find('guide-save'), login = find('guide-login'), siteLink = find('guide-site');
    const labels = {MET: 'Mettams Pool', CMT: 'Omeo Shipwreck'};
    const name = code => labels[code] || sites[code].name;
    const today = date.textContent;
    let active, pending;

    function closePicker() {
        picker.hidden = true;
        open.setAttribute('aria-expanded', 'false');
    }

    function choose(code, position) {
        closePicker();
        const shown = tabs.slice();
        pending = '';
        if (!tabs.includes(code)) {
            pending = '/guide?save=' + (tabs[position] || 'add') + '.' + code;
            shown[position] = code;
        } else {
            preference('visreport-guide', code);
        }
        date.hidden = Boolean(pending);
        date.textContent = today;
        if (form) form.hidden = !pending;
        if (login) {
            login.hidden = !pending;
            const query = pending ? '?next=' + encodeURIComponent(pending) : '';
            find('account-access').href = login.href = "{% url 'login' %}" + query;
            find('account-signup').href = "{% url 'signup' %}" + query;
        }

        const bar = open.parentNode;
        bar.classList.toggle('three', shown.length === 3);
        bar.querySelectorAll('[aria-pressed]').forEach(tab => tab.remove());
        for (const id of shown) {
            const tab = document.createElement('button');
            tab.type = 'button';
            tab.textContent = shown.length === 3 && labels[id] ? name(id).split(' ')[0] : name(id);
            tab.title = name(id);
            tab.setAttribute('aria-label', name(id));
            tab.setAttribute('aria-pressed', id === code);
            tab.onclick = () => {
                if (id === active) return;
                choose(id);
                bar.querySelector('[aria-pressed=true]').focus({preventScroll:true});
            };
            bar.insertBefore(tab, open);
        }
        if (form) form.querySelector('button').textContent = 'Save site';
        if (active === code) return;
        active = code;
        siteLink.href = '/' + code;
        siteLink.textContent = name(code);
        const weather = defaultForecast.weather.replace('/met/', '/' + sites[code].weather + '/');
        const outlook = defaultForecast.outlook.replace('/MET.json', '/' + code + '.json');
        drawWeather(code, weather, outlook);
    }

    function search() {
        results.replaceChildren();
        const query = input.value.trim().toLowerCase();
        for (const id of Object.keys(sites)) {
            if (tabs.includes(id)) continue;
            if (!(id + ' ' + name(id) + ' ' + sites[id].name).toLowerCase().includes(query)) continue;
            const option = document.createElement('button');
            option.type = 'button';
            const abbr = document.createElement('small');
            abbr.textContent = id;
            option.append(name(id), abbr);
            option.onclick = () => {
                choose(id, Number(slot.value));
                open.focus({preventScroll:true});
            };
            results.append(option);
        }
        if (!results.childElementCount) results.innerHTML = '<small class="d-block p-2">No matching site.</small>';
        results.scrollTop = 0;
    }

    open.onclick = () => {
        if (!picker.hidden) return closePicker();
        slot.replaceChildren();
        if (tabs.length < 3) slot.add(new Option('Add a site', tabs.length));
        tabs.forEach((id, i) => slot.add(new Option('Replace ' + name(id), i)));
        if (tabs.length === 3) slot.value = Math.max(0, tabs.indexOf(active));
        picker.hidden = false;
        open.setAttribute('aria-expanded', 'true');
        input.value = '';
        search();
        input.focus({preventScroll:true});
    };
    input.oninput = search;
    input.onkeydown = event => {
        if (event.key === 'Enter') results.firstElementChild?.click();
        if (event.key === 'ArrowDown') results.firstElementChild?.focus();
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

    if (form) form.onsubmit = async event => {
        event.preventDefault();
        const data = new FormData(form);
        data.set('next', pending);
        const button = form.querySelector('button');
        button.disabled = true;
        find('guide-controls').inert = true;
        try {
            const response = await fetch("{% url 'guide' %}", {method:'POST', body:data});
            if (response.status === 401) {
                location.assign("{% url 'login' %}?next=" + encodeURIComponent(pending));
                return;
            }
            if (!response.ok) throw new Error();
            tabs.splice(0, tabs.length, ...(await response.json()).tabs);
            choose(active);
            date.textContent = 'Saved';
        } catch {
            button.textContent = 'Retry save';
        } finally {
            button.disabled = false;
            find('guide-controls').inert = false;
        }
    };

    const last = preference('visreport-guide');
    const initial = tabs.includes(last) ? last : tabs[0];
    if (selection && sites[selection.site] && !selection.saved) {
        choose(selection.site, 2);
        open.click();
        slot.value = '2';
        input.value = selection.site;
        search();
    } else {
        choose(selection && tabs.includes(selection.site) ? selection.site : initial);
        if (selection?.saved) date.textContent = 'Saved';
    }
})();
