(() => {
  const table = document.getElementById('reports');
  const link = document.querySelector('a[rel="next"]');
  const status = document.getElementById('report-status');
  if (!link || !window.IntersectionObserver) return;

  const observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) load();
  }, { rootMargin: '0px 0px 600px' });

  async function load() {
    if (link.hidden) return;
    observer.disconnect();
    link.hidden = true;
    status.textContent = 'Loading older reports…';
    try {
      const response = await fetch(link.href);
      if (!response.ok) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const rows = page.querySelectorAll('#reports > tr');
      if (!rows.length) throw new Error();

      // New submissions can push a row onto the next page while we scroll.
      for (const row of rows) {
        if (!document.getElementById(row.id)) table.append(row);
      }
      const next = page.querySelector('a[rel="next"]');
      if (!next) {
        status.textContent = 'End of reports';
        return;
      }
      status.textContent = '';
      link.href = next.getAttribute('href');
      link.hidden = false;
      observer.observe(link);
    } catch {
      link.removeEventListener('click', showMore);
      status.textContent = 'Couldn’t load more reports.';
      link.hidden = false;
    }
  }

  status.textContent = '';
  function showMore(event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    load();
  }
  link.addEventListener('click', showMore);
  observer.observe(link);
})();
