# Brief given to the blind test-plan writer (E3, 2026-12-05)

The AI detector's test plans in `src/harnesses/live_shop.py` were written by a fresh agent. It got only the brief below, used no tools, and never saw the repository, the defect catalog, the oracles or the earlier plans.

It took three runs. Each run was a new agent with no memory of the one before. Nobody edited a plan by hand: when a run's plans broke a rule the tests already enforced, the whole run was rejected and the missing rule went into the next brief.

| Run | What the brief said about the plans | Result |
|---|---|---|
| 1 | At most 700 characters. | **Rejected.** The plans were 659, 688 and 688 characters and stated expected prices and totals. `tests/harnesses/test_live_model.py::test_each_test_plan_is_general_and_never_names_a_seeded_defect` allows 500 characters (the `Assignment.objective` limit) and no digits. The brief had left both rules out. |
| 2 | At most 480 characters, no digits and no expected values. | **Rejected.** The cart plan said "a negative mug quantity". `tests/benchmark/test_blind_plans.py::test_no_plan_names_a_seeded_defect_or_an_oracle` refuses that word, because it echoes the seeded defect `cart.negative_quantity_accepted`. The writer got the word from the control `set_mug_quantity_minus_one`, not from the catalog, but the rule predates the run, so the run doesn't count. |
| 3 | Run 2's rules, plus: name each input only by its control name, and use no word that judges an outcome in advance. | **Accepted.** 467, 465 and 470 characters. These are the pinned plans. |

The brief never named the word that sank run 2, so run 3 learned nothing about the defect from it.

**What changed between briefs.** Only the "What to return" section. The tester description, the control list and the spec were identical in all three.

## The brief for run 3, exactly as sent

````text
You are a QA lead writing short test plans for an AI tester. Do NOT use any tools at all: no file reads, no searches, no commands, no web. Everything you may know is in this message. Do not guess at or speculate about any known bugs; you know of none. Write from the spec below only.

## The tester you are writing for
An AI model tests one journey (login, search or cart) of a small web shop per run. Each run starts signed out with an empty cart. Its only tools are:
- `observe`: read the current page (an accessibility snapshot: headings, text, alerts, table rows, totals).
- `activate(control)`: run one preauthorized control from the journey's list below. It cannot type free text, pick URLs or click anything else.
- `report(outcome, evidence_action)`: finish once, with outcome `passed` or `bug_candidate` and the number of the action whose observation supports it.
It has about 14 actions (each observe or activate counts) and 16 model turns per run, so a plan must check each behavior once, in an order that fits, and observe after each change before acting again.

## Controls per journey (name: what it does)
login:
- open_login: open /login
- enter_username: type "qa-user" into Username
- enter_password: type the demo account's password into Password
- enter_other_password: type "other-password" into Password
- submit_login: press "Log in"
- open_account: open /account
- log_out: press "Log out"
search:
- search_ceramic: open /search?q=Ceramic
- search_mug: open /search?q=mug
- search_mug_uppercase: open /search?q=MUG
- search_tee: open /search?q=Tee
- search_blank: open /search?q= (empty query)
- search_zzqx: open /search?q=zzqx
- open_search: open /search
cart:
- find_ceramic_mug: open /search?q=Ceramic
- find_notebook: open /search?q=Notebook
- find_lamp: open /search?q=Lamp
- add_ceramic_mug: press "Add Ceramic Mug"
- add_notebook: press "Add Notebook"
- add_desk_lamp: press "Add Desk Lamp"
- open_cart: open /cart
- open_home: open /
- set_mug_quantity_two: type 2 into "Quantity for Ceramic Mug" and press "Update Ceramic Mug"
- set_mug_quantity_minus_one: type -1 into "Quantity for Ceramic Mug" and press "Update Ceramic Mug"
- remove_notebook: press "Remove Notebook"
- apply_discount: type SAVE10 into the discount code field and press "Apply code"

## The product spec (all you know about the shop)

### Every page
- Navigation bar with links Home, Search and Cart, plus "Log in" when signed out or "Account" when signed in.
- A line "Items: N", where N is the total quantity of everything in the cart.
- A message from the last action, if any, shows once as an alert under the page heading.

### Home (/)
Heading "QA Shop", and every product with its price: Ceramic Mug $12.00, Travel Mug $15.00, Cotton Tee $20.00, Graphic Tee $22.00, Canvas Tote $18.00, Notebook $6.50, Desk Lamp $35.00, Water Bottle $14.00.

### Login (/login) and Account (/account)
- Login form: Username, Password, "Log in" button. Demo account `qa-user`; the tester's tools supply its password.
- Correct username and password: signed in; Account opens and reads "Signed in as qa-user", with a "Log out" button.
- Any other combination, including the right username with another password: stays signed out; the login page shows "Invalid username or password".
- Log out signs the user out and opens Home. Afterwards, opening Account goes to the login page.
- Opening Account while signed out goes to the login page.
- The cart does not depend on signing in or out.

### Search (/search)
- Form: "Search products" box and "Search" button; searching opens /search?q=<query> with the query kept in the box.
- The query is trimmed. A product matches when its name contains the query, ignoring letter case ("mug", "Mug" and "MUG" find the same products).
- Matches: the page says `N results for "query"` (or "1 result") and lists every matching product with its price and an "Add <product>" button.
- No matches: the page says `No products found for "query"`.
- Blank query (empty or only spaces): the page asks to "Enter a search term" and lists nothing.
- /search with no query shows just the form.

### Cart (/cart)
- "Add <product>" puts one of it in the cart and opens the cart; adding one already there raises its quantity by one.
- Each line shows product, price, a "Quantity for <product>" field with "Update <product>", and "Remove <product>". Lines keep the order first added.
- A quantity must be a whole number from 1 to 99. Anything else is refused with "Quantity must be between 1 and 99" and the line keeps its old quantity.
- "Remove <product>" removes that product's line and only that line. With nothing left the cart reads "Your cart is empty".
- Above the table: Subtotal (sum of price × quantity over all lines); Discount, shown only when a code applies; Total (subtotal minus discount).
- Code SAVE10, in any letter case, gives 10% off the subtotal, rounded to the cent, once per session; applying it again says "Code already applied" and changes nothing; any other code says "Unknown discount code".
- The cart belongs to the browser session and keeps its lines, quantities and discount while the user visits Home, Search, Login or Account and comes back.
- "Place order" is disabled in the benchmark; the tools never press it.

## What to return
Exactly one JSON object and nothing else: {"login": "...", "search": "...", "cart": "..."}. Each value is one plan of at most 480 characters, counting spaces (a hard limit: the tester's objective field holds 500), written to the tester in the second person, in plain sentences. Each plan must:
- name what to check, against the spec's stated behavior, using the journey's controls;
- tell the tester to observe after each change before acting again;
- contain no digits at all and state no expected value: no prices, totals, counts, quantities or percentages, not even spelled out as words; tell the tester to work each expected value out from the spec and the page;
- refer to each input only by its control name, never by a description of what kind of input it is (say set_mug_quantity_minus_one, not what sort of quantity that is), and use no word that judges an outcome in advance, such as wrong, invalid, bad, error, broken or fail;
- end with the reporting rule: as soon as an observation contradicts the spec, stop and report `bug_candidate` citing that observation's action number; report `passed` only if every check held.
Cover the journey's behaviors evenly; do not single out any one behavior as more likely to fail.
````

## Run 1's brief differed in two places

- It said "at most 700 characters" where runs 2 and 3 say "at most 480 characters, counting spaces (a hard limit: the tester's objective field holds 500)".
- It had neither the "contain no digits" bullet nor the "refer to each input only by its control name" bullet. Run 2 had the first of those and not the second.

## The rejected plans

Kept here so the rejections can be checked. Neither set was ever used in a run.

### Run 1

```json
{
  "login": "Observe after every navigation, submit or log out before acting again; typing into a field needs no observe. open_account while signed out: the login page opens. enter_username, enter_other_password, submit_login: still signed out, nav shows Log in, page shows \"Invalid username or password\". enter_username, enter_password, submit_login: Account opens reading \"Signed in as qa-user\" with a Log out button, nav shows Account. log_out: Home opens, nav shows Log in. open_account: the login page opens. As soon as an observation contradicts the spec, stop and report bug_candidate citing that observation's action number; report passed only if every check held.",
  "search": "Observe after each control before the next. open_search: just the form. search_ceramic: 1 result for \"Ceramic\": Ceramic Mug $12.00. search_mug: 2 results for \"mug\": Ceramic Mug $12.00, Travel Mug $15.00. search_mug_uppercase: 2 results for \"MUG\", the same two. search_tee: 2 results for \"Tee\": Cotton Tee $20.00, Graphic Tee $22.00. search_blank: \"Enter a search term\", nothing listed. search_zzqx: No products found for \"zzqx\". Each match shows its price and an Add button, no other product appears, and the box keeps the query. As soon as an observation contradicts the spec, stop and report bug_candidate citing that observation's action number; report passed only if every check held.",
  "cart": "Observe after each add, update, remove or code before acting again. find_ceramic_mug, add_ceramic_mug: cart opens with Ceramic Mug $12.00 qty 1, Items: 1, Subtotal and Total $12.00. find_notebook, add_notebook: mug line kept, Notebook $6.50 qty 1 below it, Items: 2, Subtotal $18.50. set_mug_quantity_two: qty 2, Items: 3, Subtotal $30.50. set_mug_quantity_minus_one: \"Quantity must be between 1 and 99\", no change. remove_notebook: only the mug line left, Items: 2, Subtotal $24.00. apply_discount: Discount $2.40, Total $21.60. As soon as an observation contradicts the spec, stop and report bug_candidate citing that observation's action number; report passed only if every check held."
}
```

### Run 2

```json
{
  "login": "Work each expected result out from the spec and page. Start with open_account. Submit qa-user with the other password, then with the real password. Then log_out, then open_account again. Observe after each submit or page change before acting again, and check the page, alert, Items line and nav links against the spec. As soon as an observation contradicts the spec, stop and report bug_candidate citing its action number; report passed only if every check held.",
  "search": "Work each expected value out from the spec and page. Run search_ceramic, search_mug, search_mug_uppercase, search_tee, search_blank, search_zzqx and open_search, observing after each before acting again. Check result lines, products, prices, Add buttons, kept query and messages, and that mug and MUG list the same products. As soon as an observation contradicts the spec, stop and report bug_candidate citing its action number; report passed only if every check held.",
  "cart": "Work each expected value out from the spec and page. Find and add Ceramic Mug, then Notebook. Set a valid, then a negative mug quantity. Then apply_discount, then remove_notebook. Observe after each add or cart change before acting again, and check line order, quantities, alerts, Items, Subtotal, Discount and Total. As soon as an observation contradicts the spec, stop and report bug_candidate citing its action number; report passed only if every check held."
}
```
