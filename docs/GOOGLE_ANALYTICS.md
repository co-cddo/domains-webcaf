# Google Analytics

WebCAF can load either a Google Analytics 4 (GA4) tag or the existing Google Tag Manager (GTM) integration. Analytics
is disabled unless the `GOOGLE_ANALYTICS_ID` environment variable contains a valid GA4 measurement ID (`G-XXXXXXXXXX`)
or GTM container ID (`GTM-...`). The ID is public configuration, not a credential, but it is kept outside the
application so each deployment can be configured independently.

## Sandbox configuration

Configure this GitHub Environment variable in the **Sandbox** environment:

```text
GOOGLE_ANALYTICS_ID=<Sandbox GA4 measurement ID>
```

The Sandbox and dev deployment workflows pass their environment's `GOOGLE_ANALYTICS_ID` to the ECS task. Staging and
production workflows do not pass a Google Analytics ID.

## Consent behaviour

The GA4 and GTM script snippets are rendered with an inert script type. They are activated only when both
`cookies_preference_set=true` and `cookies_accepted=true` are present. When optional analytics is configured, the shared
layout shows the cookie notice on every WebCAF page until a valid preference is saved, including direct Help-page or
bookmarked signed-in entry. The Cookies page at `/public/cookies/` is exempt because its form serves the same purpose;
PDFs are also excluded. No notice is shown when `GOOGLE_ANALYTICS_ID` is absent or invalid, but the Cookies page remains
available. Users can save a choice through either the notice or the Cookies settings form.

- Acceptance is stored as `cookies_preference_set=true` together with `cookies_accepted=true`.
- Rejection is stored as `cookies_preference_set=true` together with `cookies_accepted=false` and leaves analytics inactive.
  Submitting rejection also stops a running GA4 tag before the page navigates, so it cannot send further events.
- A standalone `cookies_accepted=true` cookie is **not** sufficient consent. Missing, invalid or incomplete preference
  values leave analytics inactive and, where optional analytics is configured, show the notice on every eligible page
  until a valid choice is saved.

A previous acceptance is honoured only while the valid two-cookie pair is retained. The GTM no-JavaScript iframe also
requires this acceptance pair. Essential cookies remain enabled for either choice. See
[Cookie consent](../README.md#cookie-consent) for preference retention and cookie attributes.

GA4 page views use a fixed, non-personal page title so that names present in some browser page titles are not sent to Google.

GA4 does not receive the browser's current URL or referrer. Instead, `page_location` uses a synthetic URL containing the
stable Django route name, and `page_referrer` uses the previously tracked route name from browser session storage. For
example, GA4 may receive `/analytics/edit-system` rather than `/edit-system/123/?token=...`. The first tracked page in a
browser tab uses `/analytics/direct` as its referrer. This prevents query strings, fragments, authentication parameters,
and database identifiers from being included while keeping page journeys distinguishable. The session-storage value is
only created after analytics consent, contains no user information, and is removed when analytics consent is rejected.

GA4 sets `_ga` and `_ga_<suffix>` (the measurement ID without `G-`) as host-only cookies at `/`. The rejection response
expires those cookies, and the browser also clears copies from the earlier automatic-domain configuration where it
finds WebCAF's stream cookie.

## Validation

After deploying to Sandbox:

1. Open Start in a fresh browser profile with developer tools open. Enable **Preserve log** in the Network panel.
2. Confirm that the notice appears, no requests to `googletagmanager.com/gtag/js` or GA4 `collect` endpoints occur, and
   the Application panel shows no `_ga` cookies or `webcaf_analytics_previous_page` session-storage value.
   Repeat with fresh preferences when opening Help or a bookmarked signed-in page directly. Confirm the notice appears
   without visiting Start. Open Cookies directly and confirm there is no notice above its settings form.
3. Set only `cookies_accepted=true`, leaving `cookies_preference_set` absent, and reload Start. Confirm that analytics
   remains inactive and the notice still appears. Repeat with only `cookies_preference_set=true`, and with invalid
   preference values; neither incomplete nor invalid preferences should enable analytics.
4. Choose **Reject analytics cookies**. Confirm that `cookies_preference_set=true` and `cookies_accepted=false` are saved,
   the Cookies page shows the confirmation, and analytics remains inactive. Follow the confirmation return link and
   confirm it returns to the originating page with no notice. Other WebCAF pages should no longer show the notice either.
   Reopen the browser with the same profile and check that it remembers the rejection.
5. Open Cookies through the footer, select **Use cookies that measure my website use**, and choose **Save cookie settings**.
   Confirm that both `cookies_preference_set=true` and `cookies_accepted=true` are saved, and a request to
   `https://www.googletagmanager.com/gtag/js?id=<measurement-id>` succeeds. To check banner acceptance as well, clear both
   preference cookies, reopen Start and choose **Accept analytics cookies**; expect the same cookie pair and tag request.
   Check that `_ga`, the configured stream's cookie (for example, `_ga_XXXXXXXXXX`) and the session-storage value
   are present and acceptance survives a browser restart.
6. In the Network panel, filter for `collect` and confirm page-view requests use the measurement ID configured for
   Sandbox (shown here as `G-XXXXXXXXXX`).
7. Inspect the `dl` (`page_location`) and `dr` (`page_referrer`) parameters. Confirm both use `/analytics/<route-name>`,
   with no names, email addresses, database IDs, query strings, fragments, or authentication values.
8. Confirm the page view in the Sandbox GA4 data stream's Realtime report. To use DebugView, first enable debug mode
   with the Google Analytics Debugger browser extension. If dev and Sandbox share the stream, use the hostname in
   `page_location` to distinguish Sandbox events.
9. With GA4 active on the Cookies page, clear the Network log, select **Do not use cookies that measure my website use**,
   and save. Confirm no GA4 requests start from the submitting page or on the confirmation page. Confirm the rejection
   pair is saved, both GA4 cookies and the session-storage value are gone, and navigation doesn't recreate them.
10. While analytics is rejected, sign in through One Login and save the system details on a draft assessment. Confirm
    the change persists, the sign-in session continues and there are still no GA4 requests.

Capture the Network and Application panels for the fresh visit, acceptance, rejection and withdrawal as evidence
for the ticket.
