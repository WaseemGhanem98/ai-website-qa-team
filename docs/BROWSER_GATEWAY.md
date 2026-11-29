# Browser gateway

`src/browser/gateway.py` implements Issue #4. A worker never touches Playwright directly. It opens one `Gateway` per attempt and sends typed `ActionRequest`s. The gateway owns the browser, the network policy, secrets and the authoritative action log.

## Actions

| Kind | Fields | Notes |
|---|---|---|
| `navigate` | `path` | Absolute same-origin path only. Checked before any network request. |
| `click` | `locator` | Blocked when the element is marked `data-qa-destructive` or its visible name matches the destructive list (place order, pay, purchase, delete account, ...). |
| `fill` | `locator` and one of `value` or `secret_ref` | The gateway injects secret values, only into `input[type=password]` (`secret_target_not_password` otherwise). The log records only the reference. |
| `select` | `locator`, `value` | Selects by option label. |
| `press` | `key`, optional `locator` | A fixed key allowlist. Enter checks the requested control, actual focus, and any default form submitter before activation. |
| `observe` | none | The accessibility snapshot of the page. At most 1,500 characters, marked `untrusted` and `truncated`. Secret values are redacted. |
| `screenshot` | `label` | Returns an `EvidenceRef`. Inputs that received a secret are masked. |

A `Locator` uses exactly one of `role` (with optional `name`), `label`, `text` or `test_id` (`data-testid`). It has no CSS or XPath, so a verifier can replay the steps on a fresh page.

Every action gets a monotonic `action_id` and one line in `<artifacts>/<job>/<attempt>/actions.jsonl`, including blocked and failed actions. Outcomes are `ok`, `blocked` (policy refused it) or `error` (a sanitized code such as `element_not_found`, `ambiguous_element` or `timeout`). Raw browser errors never leave the gateway. `max_actions` bounds an attempt. Further actions return `blocked` with `action_budget_exhausted`.

## Network policy

Every browser request passes a context-level route:

- The scheme, host and port must equal the scoped origin. Anything else is refused (`origin_out_of_scope`).
- Paths under `denied_path_prefixes` (default `/__bench/`) are refused after percent-decoding (`path_denied`).
- GET and HEAD are allowed. POST is allowed for documents, XHR and fetch. Other methods are refused (`method_denied`).
- The gateway fetches each allowed request itself with redirects disabled. A redirect target must pass the same checks. A document redirect becomes a refresh page, so the next hop is a new navigation that the route sees again (ADR-010). A subresource redirect is refused. `max_redirects` bounds a chain.
- Document responses with `Content-Disposition: attachment` are refused (`download_blocked`). Downloads are also disabled at the context.
- WebSockets are routed locally and closed without connecting. Popups are closed. Service workers are blocked.
- Workers of every kind are forbidden. Every served document gets `Content-Security-Policy: worker-src 'none'`, combined with the site's own policy rather than replacing it. A SharedWorker's requests never reach the context route, so without this a page could send same-origin requests that skip the method and path rules, with no denial line. Blocked worker creation is a browser CSP violation, not a `Denial` in `network.jsonl`.
- Chromium's own network stack is pointed at a per-gateway sink proxy (`--proxy-server` plus `--proxy-bypass-list=<-loopback>`, so loopback is not exempt). Routed requests never use it, because Playwright fetches and fulfills them. Some requests skip context routes entirely: speculation-rules prefetch and prerender, and audio worklets. A probe showed them reaching denied paths and another origin. The sink answers every request with 403 and records it as an `unrouted_request` denial, keeping the method and at most 2,048 characters of the request line. The switches are passed raw on purpose. Playwright's `proxy` option would also send `route.fetch` through the sink.
- WebRTC UDP is forbidden (`--force-webrtc-ip-handling-policy=disable_non_proxied_udp`). Without it, a page sent STUN packets to a local UDP listener.
- Probed and found routed, so they are policed normally: `sendBeacon`, keepalive `fetch`, `<link rel=prefetch|preload|modulepreload>`, `EventSource`, paint worklets, `<a ping>` and dedicated workers.

A refused document request gets a 204, so the page stays where it was instead of showing a browser error page. Each refusal is a `Denial` line in `network.jsonl`, with the current `action_id`. When the main document of an action is refused, the action's outcome is `blocked` with that reason.

Action results report the page URL with any secret value replaced by `[secret:<name>]`, because a page can reflect typed values into its URL.

## Evidence

`EvidenceRef` carries `job_id`, `attempt`, `action_id`, a path relative to the artifacts root and a SHA-256 of the file. Playwright traces are off by default because they record typed values, including synthetic secrets. With `record_trace=True`, the trace reference is marked `sensitive`.

## Limits

- This is still browser-level policy, not OS egress isolation, which remains planned. Preconnect and DNS prefetch now reach the sink rather than a target, though Chromium may still resolve names. Anything that does not go through Chromium's proxy settings is outside these tests.
- The scope reuses the loopback-only benchmark origin rule. External targets need the SECURITY.md work first.
- The deterministic Login worker uses the gateway (one policy, one action log). The #15 harness needs an adapter from its `observe()`/`activate(control)` protocol. That waits on the joint decision about named controls vs. discovered elements.
