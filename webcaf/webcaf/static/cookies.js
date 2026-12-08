const activateAnalyticsScript = () => {
  const script = document.querySelector('[data-analytics-script]');
  if (!script) {
    return;
  }
  const newScript = document.createElement('script');
  newScript.type = 'application/javascript';
  newScript.nonce = script.nonce;
  newScript.id = 'activated-analytics-script';
  newScript.textContent = script.textContent;
  script.parentNode.replaceChild(newScript, script);
};

const clearAnalyticsSession = () => {
  try {
    window.sessionStorage.removeItem('webcaf_analytics_previous_page');
  } catch (error) {
    // Session storage may be unavailable in privacy-restricted browsers.
  }
};

const ga4MeasurementId = document.querySelector('[data-ga4-measurement-id]')?.dataset.ga4MeasurementId;
const ga4DisableFlag = ga4MeasurementId ? `ga-disable-${ga4MeasurementId}` : null;
let rejectionPending = false;

const clearAnalyticsCookies = () => {
  const streamCookie = `_ga_${ga4MeasurementId.slice(2)}`;
  const countStreamCookies = () => document.cookie.split(';')
    .filter(cookie => cookie.trimStart().startsWith(`${streamCookie}=`)).length;
  let remaining = countStreamCookies();
  if (!remaining) {
    return;
  }

  // Older tags used GA4's automatic domain. Remove the shared-name cookie only
  // at scopes where we can also remove a cookie for WebCAF's own stream.
  const domains = [undefined];
  const labels = window.location.hostname.split('.');
  for (let index = 0; index < labels.length - 1; index++) {
    domains.push(labels.slice(index).join('.'));
  }
  for (const domain of domains) {
    Cookies.remove(streamCookie, { domain });
    const count = countStreamCookies();
    if (count < remaining) {
      Cookies.remove('_ga', { domain });
      remaining = count;
    }
    if (!remaining) {
      break;
    }
  }
};

const applyAnalyticsPreference = () => {
  const accepted = Cookies.get('cookies_preference_set') === 'true' && Cookies.get('cookies_accepted') === 'true';
  if (ga4DisableFlag) {
    window[ga4DisableFlag] = rejectionPending || !accepted;
  }
  if (accepted && !rejectionPending) {
    activateAnalyticsScript();
  } else if (!accepted) {
    clearAnalyticsSession();
    if (ga4DisableFlag) {
      clearAnalyticsCookies();
    }
  }
};

// Consent applies on every page, including pages without a cookie notice.
applyAnalyticsPreference();

if (ga4DisableFlag) {
  for (const form of document.querySelectorAll('[data-cookie-preference-form]')) {
    form.addEventListener('submit', event => {
      const preference = event.submitter?.name === 'analytics'
        ? event.submitter.value
        : new FormData(form).get('analytics');
      if (preference === 'false') {
        // Stop the running tag before navigation; the POST still saves the choice.
        rejectionPending = true;
        window[ga4DisableFlag] = true;
      }
    });
  }

  if ('BroadcastChannel' in window) {
    const channel = new BroadcastChannel('webcaf-cookie-preference');
    channel.addEventListener('message', applyAnalyticsPreference);
    if (document.querySelector('[data-cookie-preference-saved]')) {
      channel.postMessage('saved');
    }
  }

  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      rejectionPending = false;
      applyAnalyticsPreference();
    }
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      applyAnalyticsPreference();
    }
  });
}
