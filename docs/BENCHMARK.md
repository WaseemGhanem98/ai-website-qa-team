# Shop benchmark

`benchmark/shop/` implements Issue #2. It is a synthetic store with Login, Search and Cart, held in memory, with twelve switchable seeded defects. Checkout never purchases anything. The original `benchmark/demo_website` Login fixture is unchanged, because the deterministic Login worker and its tests depend on it.

## Run it

```bash
uv run python -m scripts.run_shop --port 8001 --admin-port 8002
```

`BENCHMARK_DEFECTS` takes a comma-separated list of defect IDs. An empty value is the clean control. Unknown IDs stop startup. The runner prints how many defects are active, not which ones.

## Parts

| Part | Who may see it | Purpose |
|---|---|---|
| Shop app (`app.py`) | Detector workers, through the gateway | The system under test |
| Admin app (`app.py`, separate port) | The evaluation runner only | `POST /reset` clears all sessions and carts, and `GET /health` reports the active defect count. It is never in a worker's scope. The gateway also denies `/__bench/` on the shop port. |
| Defect catalog (`defects.py`) | Repo readers | Twelve IDs, each with its journey and one oracle |
| Oracles (`oracles.py`) | The verifier only | One scripted expected-behavior check per defect, run through a fresh gateway. The result is `pass`, `fail` or `inconclusive`. |
| Hidden manifest | Elad and offline scoring | Which defects are active in each scenario. It must live outside the repository, and `load_manifest` refuses any path inside it. Run receipts record only its SHA-256. |

`uv run python -m scripts.make_manifest ~/qa-private/manifest.json --seed N` writes a manifest with three clean scenarios per journey and one scenario per defect, in seeded random order.

## Oracles

| Defect | Oracle | Check |
|---|---|---|
| `login.valid_rejected` | `login.valid_credentials_grant_access` | The synthetic account reaches "Signed in as qa-user". |
| `login.wrong_password_accepted` | `login.invalid_password_rejected` | A wrong password shows "Invalid username or password". |
| `login.logout_keeps_session` | `login.logout_ends_session` | After logout, `/account` redirects to `/login`. |
| `search.case_sensitive` | `search.case_insensitive_match` | `MUG` finds 2 results. |
| `search.drops_last_result` | `search.returns_all_matches` | `Tee` finds 2 results. |
| `search.empty_query_error` | `search.empty_query_prompts` | An empty query shows "Enter a search term". |
| `search.no_results_message_missing` | `search.no_results_message` | An unmatched query shows "No products found". |
| `cart.total_ignores_quantity` | `cart.total_reflects_quantity` | 2 × Ceramic Mug totals $24.00. |
| `cart.remove_wrong_item` | `cart.remove_removes_selected_item` | Removing Notebook keeps Ceramic Mug. |
| `cart.negative_quantity_accepted` | `cart.rejects_non_positive_quantity` | Quantity -1 is rejected, and the total stays $12.00. |
| `cart.not_persisted` | `cart.persists_across_pages` | The cart survives a visit to the home page. |
| `cart.discount_applied_twice` | `cart.discount_applied_once` | SAVE10 on a $35.00 lamp totals $31.50. |

Tests check that every oracle passes on the clean shop and that each defect makes its own oracle fail. Some defects can also trip a neighboring oracle: for example, a cart that forgets items breaks the multi-step cart checks. Scoring maps each finding to a defect through the manifest, not through which oracle fired first.

## Isolation rules

- Detector workers get the shop origin through the gateway, and nothing else: no file access, no admin port, no oracle module, no manifest.
- The defect code is in the repository. Whoever writes detector prompts or harness behavior for an evaluation must not tune them against this code or the manifest. Record who did what in the development log.
- Reset between trials through the admin port. Each gateway attempt also starts with a fresh browser context and cookies.

## Baseline detector

`benchmark/shop/detector.py` is a deterministic, no-cost detector for the three journeys. It explores with the named controls and applies only generic QA checks:
- server errors and negative amounts;
- line items that don't add up to the subtotal, or a total that doesn't follow from subtotal and discount;
- searches that show nothing, or miss a product the site already listed;
- items that vanish, or a removed item that stays;
- login outcomes that contradict the credentials it chose, and a session that survives logout.

A test enforces that it never imports the oracles, the defect list, the shop app or the manifest.

Measured on the seeded shop: 0 findings on the clean shop in all three journeys, and 10 of 12 seeded defects flagged. It misses `search.drops_last_result`, because it can't know a product is missing, and `cart.discount_applied_twice`, because the arithmetic stays self-consistent. It is a baseline for the single-vs-multi comparison and an offline demo path, not the AI harness.

