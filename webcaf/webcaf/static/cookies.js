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


// Consent applies on every page, including pages without a cookie notice.
if (Cookies.get('cookies_preference_set') === 'true' && Cookies.get('cookies_accepted') === 'true') {
  activateAnalyticsScript();
} else {
  clearAnalyticsSession();
}
