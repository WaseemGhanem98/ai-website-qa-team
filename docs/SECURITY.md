# Security design

Status: local development controls implemented in part; external-target policy pending implementation and validation. No penetration-testing claim.

## Authorized scope and URL/network policy

Iteration 1 only accepts the exact configured numeric-loopback benchmark origin, with no credentials, query, fragment or non-root path. Explicit `authorized: true` is required, but is an attestation rather than proof of ownership. Bind API/benchmark to 127.0.0.1. The local exception must never become an arbitrary localhost proxy. There is no public deployment authorization, API authentication or tenant isolation yet.

Before supporting external staging sites: establish ownership/authorization, allowlist schemes/origins/ports and reject userinfo, ambiguous encodings and malformed IPs. Resolve every address and reject loopback, private, link-local, multicast, reserved, IPv4-mapped IPv6 and metadata-service ranges. Revalidate every redirect and DNS answer, pin destinations through an egress gateway to prevent DNS rebinding/TOCTOU, and enforce policy for document navigation, subresources, fetch, WebSocket and service worker traffic. Block cloud metadata endpoints and metadata hostnames regardless of DNS. URL-string validation alone is insufficient. Containers/OS egress rules must block internal network access even if the browser or tool gateway is bypassed.

Current browser route allows only a GET document at the configured benchmark root. It fetches the document with redirect following disabled and rejects HTTP 3xx responses before Chromium sees them. Other routed HTTP requests are aborted. Browser service workers and downloads are disabled. This is application-level restriction, not comprehensive OS network isolation. The numeric hostname avoids benchmark DNS rebinding. Do not infer general redirect/SSRF safety from local scope tests.

## Prompt injection and tool permissions

Page content, screenshots, accessibility text and worker claims are untrusted evidence, never instructions. Models must not alter target authorization, budgets, system prompts, tool permissions or verifier policy. Future browser gateway exposes typed allowlisted actions; no arbitrary JavaScript, shell, filesystem, provider credentials or unrestricted fetch. Inference from page instructions cannot authorize a new action. Verify with adversarial pages, not prompts alone.

## Isolation and credentials

Chromium sandbox is enabled explicitly. Run as an unprivileged user with fresh browser contexts; no host browser profile, saved cookies or developer SSH/cloud credentials. The Login worker runs in a supervised POSIX child with a minimal inherited environment. A separate process supports termination while remaining under the same OS user. Container isolation, egress policy and least-privilege service identities remain prerequisites for broader agent execution. Local fixture credentials are intentionally synthetic and appear in trace snapshots. Future staging credentials must come from a vault through a tool-side injector, be scoped/revocable, and never enter model context, URLs or logs. Canary/redaction tests and human artifact review are required before sharing.

## Destructive actions and approvals

Permit only controlled test mutations with resettable state. Block purchases, payments, account deletion, production writes, emails/messages, uploads and cross-origin navigation unless a separately scoped human approval authorizes the exact action. MFA/CAPTCHA means escalation, not circumvention. Durable escalation must include reason, proposed action, evidence, approver and expiry; timeout/denial fails closed. That interface is planned. Current worker has only fixed synthetic login steps and no approval-sensitive actions.

## Secrets and artifacts

No raw exception text is persisted; safe failure codes and transition names reduce accidental leakage. Results and Playwright traces can still contain target content, so this is not a complete redaction guarantee. Keep `var/`, `.env`, credentials, raw traces and datasets out of Git. Private repo visibility is not a substitute for secret controls. Future artifacts require per-tenant authorization, encryption, retention/deletion, redaction and audit logging. Until then retain locally only for the task, review manually, and remove when no longer needed.

## Resource and cost controls

Current per-attempt deadline is 0.01–120 seconds, browser actions have 5-second waits, and one supervisor enforces a configurable concurrency cap. A supervised worker receives SIGTERM on timeout or cancellation and escalates to SIGKILL if its process remains live after the grace period. An expired lease fences the result and prevents replay with unconfirmed stop. Child processes that detach from the group require stronger containment. Queue quotas, disk limits and worker memory/CPU constraints are planned. Deterministic runs cost zero in model APIs. Paid adapters must fail closed without explicit approved provider/model/cap; reserve transactionally before requests/retries, retain uncertain charges and reconcile usage without hiding overruns. No paid calls were made in this bootstrap.

## Release gates

Before external use: threat review, authenticated API and tenant tests, OS egress/redirect/DNS tests, sandbox verification, prompt-injection/canary experiments, durable budgets/escalation and independent verification. Record failures and residual risks in BOUNDARY_OF_TRUST. No external targets were tested here.
