// This file configures the initialization of Sentry on the client.
// The added config here will be used whenever a users loads a page in their browser.
// https://docs.sentry.io/platforms/javascript/guides/nextjs/

import * as Sentry from "@sentry/nextjs";

Sentry.init({
  enabled: process.env.NODE_ENV === "production",
  dsn: "https://e53f598b00b8053babc9e372687d3fe9@o4511291487682560.ingest.de.sentry.io/4511291496923216",

  // 10% trace sampling. The setup default of 100% burns the free-tier quota
  // once real traffic arrives and adds payload weight to every page view;
  // a tenth is plenty to see latency shape. Errors are not sampled - this
  // only thins performance traces.
  tracesSampleRate: 0.1,

  // GDPR: do not send IPs, headers, or cookies. Consistent with PostHog ip=0 setting.
  sendDefaultPii: false,

  // Errors thrown by scripts the visitor's app injects into the page, not by
  // ours. The Facebook/Instagram in-app browser on Android injects
  // `app://navigation_performance_logger_android`, whose postMessage bridge
  // throws "Java object is gone" when the webview tears down (Sentry
  // JAVASCRIPT-NEXTJS-Q, 2026-12-17: every frame in that file, nothing of
  // ours on the stack). We cannot fix it and it would otherwise page us on
  // every social-traffic spike, so drop frames from app:// sources outright
  // and the bridge's message as a belt-and-braces match.
  denyUrls: [/^app:\/\//],
  ignoreErrors: [/Java object is gone/],
});

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
