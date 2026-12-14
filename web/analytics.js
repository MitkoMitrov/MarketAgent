(() => {
  if (location.protocol !== 'https:' || location.hostname !== 'mitko.mk'
    || !location.pathname.startsWith('/MarketAgent/')) return;

  const measurementId = 'G-5J3W5EZLQL';
  // Share the portfolio preference across both sites on this origin.
  const storageKey = 'mitko.analytics.v1';
  const disableKey = 'ga-disable-' + measurementId;
  const footer = document.querySelector('[data-analytics-footer]');
  const panel = footer.querySelector('[data-analytics-panel]');
  const preferences = footer.querySelector('[data-analytics-preferences]');
  const status = footer.querySelector('[data-analytics-status]');
  const accept = footer.querySelector('[data-analytics-accept]');
  const decline = footer.querySelector('[data-analytics-decline]');
  let choice = null;
  let initialized = false;
  let reportOpen = false;
  try { choice = localStorage.getItem(storageKey); } catch { /* Storage may be unavailable. */ }

  function trackReportOpen() {
    const isReportOpen = location.hash === '#report';
    if (isReportOpen && !reportOpen && initialized && choice !== 'denied') {
      window.gtag('event', 'marketagent_report_open', { project_id: 'marketagent' });
    }
    reportOpen = isReportOpen;
  }

  function startAnalytics() {
    window[disableKey] = false;
    if (initialized) return;
    initialized = true;
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    window.gtag('consent', 'default', {
      analytics_storage: 'granted',
      ad_storage: 'denied',
      ad_user_data: 'denied',
      ad_personalization: 'denied',
    });
    window.gtag('js', new Date());
    window.gtag('config', measurementId, {
      allow_google_signals: false,
      allow_ad_personalization_signals: false,
      project_id: 'marketagent',
      ...(new URLSearchParams(location.search).get('analytics_debug') === '1' ? { debug_mode: true } : {}),
    });
    const script = document.createElement('script');
    script.async = true;
    script.dataset.analyticsLoader = '';
    script.src = 'https://www.googletagmanager.com/gtag/js?id=' + measurementId;
    document.head.appendChild(script);
    trackReportOpen();
  }

  function stopAnalytics(reload) {
    window[disableKey] = true;
    for (const cookie of document.cookie.split(';')) {
      const name = cookie.split('=')[0].trim();
      if (!/^_ga(?:_|$)/.test(name)) continue;
      for (const domain of ['', '; Domain=mitko.mk', '; Domain=.mitko.mk']) {
        document.cookie = name + '=; Max-Age=0; Path=/' + domain + '; SameSite=Lax; Secure';
      }
    }
    if (initialized && reload) location.reload();
  }

  function showPreferences(moveFocus = false) {
    panel.hidden = false;
    preferences.setAttribute('aria-expanded', 'true');
    status.textContent = choice === 'denied' ? 'Analytics is currently off.' : 'Analytics is currently on.';
    accept.textContent = choice === 'denied' ? 'Enable analytics' : 'Keep analytics on';
    if (moveFocus) accept.focus();
  }

  function saveChoice(next) {
    choice = next;
    let saved = false;
    try {
      localStorage.setItem(storageKey, next);
      saved = localStorage.getItem(storageKey) === next;
    } catch { /* Apply the choice for this visit. */ }
    panel.hidden = true;
    preferences.setAttribute('aria-expanded', 'false');
    preferences.focus();
    if (next === 'denied') stopAnalytics(saved);
    else startAnalytics();
    if (!saved) {
      showPreferences();
      status.textContent += ' Your browser could not save this choice. It applies only to this page.';
    }
  }

  footer.hidden = false;
  preferences.addEventListener('click', () => showPreferences(true));
  accept.addEventListener('click', () => saveChoice('granted'));
  decline.addEventListener('click', () => saveChoice('denied'));
  window.addEventListener('hashchange', trackReportOpen);
  window.addEventListener('storage', event => {
    if (event.key !== storageKey || event.newValue !== 'denied') return;
    choice = 'denied';
    showPreferences();
    stopAnalytics(true);
  });
  if (choice === 'denied') stopAnalytics(false);
  else {
    startAnalytics();
    if (choice !== 'granted') showPreferences();
  }
})();
