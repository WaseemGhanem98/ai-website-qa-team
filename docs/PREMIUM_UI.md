# Premium workspace presentation

The redesign starts from `2bbb6fb`, the Deep Scan merge on `main`. The
[post-merge CI run](https://github.com/WaseemGhanem98/ai-website-qa-team/actions/runs/47749247984)
passed before this branch started.

## Design decisions

- The shell uses a quiet canvas, bordered surfaces, a single indigo primary action, and a
  compact type scale. Status and severity use written labels with modest colored indicators.
  The same CSS tokens serve light and dark modes.
- The launcher shows agent and journey counts on the mode controls. Target, model, spend,
  and consent share a review column on wide screens. Narrow screens follow the form's reading
  order. The operator's configured capabilities determine which modes are available.
- History keeps the data table at wider widths and stacks labeled cells on phones. Job links,
  the Deep Scan history, logout, and operator navigation retain their existing destinations.
- Reports prioritize the outcome and independently verified evidence. Lead screenshots show
  the upper-left area at its original size so values stay legible. Each links to the full
  image. Reproduction steps, raw detector output,
  rejected or unresolved claims, and run context open on demand.
- Deep Scan agent cards associate verified findings with the reporting agent and link to the
  replay. Swarm cards show usage when its job records supply it. Solo comparisons retain the
  recorded metrics and their informal label.

## Before and after

These are Playwright screenshots of the rendered web app with synthetic run records. The
Cart image was captured from the seeded loopback benchmark after adding the mug and changing
its quantity to two. The linked images are resized top-of-page excerpts of the full captures.

| Screen | Before | After |
| --- | --- | --- |
| Launch at 1280 px | [Before](ui/before-desktop-launch.webp) | [After](ui/after-desktop-launch.webp) |
| Solo evidence at 1280 px | [Before](ui/before-desktop-solo.webp) | [After](ui/after-desktop-solo.webp) |
| Deep Scan at 820 px | [Before](ui/before-tablet-deep.webp) | [After](ui/after-tablet-deep.webp) |
| History at 390 px | [Before](ui/before-mobile-history.webp) | [After](ui/after-mobile-history.webp) |

The browser fixture captures login, history, launch, Solo, Deep Scan, Swarm, and an error page
at 1280, 820, and 390 px. Set `QA_UI_SCREEN_DIR` to export the full PNGs.
`QA_UI_EVIDENCE_IMAGE` optionally supplies a PNG for the evidence fixture.

```bash
QA_UI_SCREEN_DIR=/tmp/qa-ui-after uv run pytest -q tests/frontend/test_premium_ui.py
```

## Files and verification

- `frontend/web/style.css` contains the shared typography, surface, spacing, interaction,
  focus, and responsive layout rules.
- `frontend/web/app.py` and `frontend/web/deep_scan.py` update presentation using existing
  records and evidence routes.
- Browser and frontend tests cover keyboard navigation, report order, screenshot bounds,
  reduced motion, light and dark summary text contrast at 4.5:1, and layout at all three
  widths. The browser workflow checks use loopback and mocked OpenAI transport.
- Solo result costs and Swarm costs are displayed when returned by their job records. Missing
  legacy usage stays unavailable. Deep Scan history has run links because its existing index
  supplies IDs. Cross-browser and assistive-technology audits remain outside this Chromium
  verification.

The final focused run passed **203 tests** across the frontend, browser startup, the documented
Solo quickstart, Deep Scan and Swarm, and model-error diagnostics. Ruff lint, Ruff formatting,
mypy, and the diff check also passed locally. Full repository CI runs on the review branch.
Elad's review led to a further **39 passing tests** covering native-size evidence previews,
Swarm usage and the responsive suite. The preview links continue to open the whole image.
