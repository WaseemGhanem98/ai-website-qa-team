# QA Shop: public behavior spec

This is the product spec a tester gets for the QA Shop. It describes how the shop should behave, as a user sees it. It says nothing about which behaviors are broken. The AI detector's test plans (E3) were written by a fresh agent that saw only this file and the control list in `benchmark/shop/controls.py`.

## Every page

- **Navigation.** A bar with links to Home, Search and Cart. It also has "Log in" when signed out, or "Account" when signed in.
- **Item count.** A line reads "Items: N", where N is the total quantity of everything in the cart.
- **Messages.** A message from the last action, if any, shows once as an alert under the page heading.

## Home (`/`)

The heading is "QA Shop". The page lists every product with its price:

| Product | Price |
|---|---|
| Ceramic Mug | $12.00 |
| Travel Mug | $15.00 |
| Cotton Tee | $20.00 |
| Graphic Tee | $22.00 |
| Canvas Tote | $18.00 |
| Notebook | $6.50 |
| Desk Lamp | $35.00 |
| Water Bottle | $14.00 |

## Login (`/login`) and Account (`/account`)

- **The login form.** It has a Username field, a Password field and a "Log in" button. The demo account is `qa-user`, and the tester's tools supply its password.
- **Correct username and password.** The shop signs the user in and opens Account, which reads "Signed in as qa-user" and has a "Log out" button.
- **Any other combination,** including the right username with another password: the user stays signed out. The login page shows "Invalid username or password".
- **Log out.** It signs the user out and opens Home. After that, opening Account goes to the login page.
- **Signed out.** Opening Account goes to the login page.
- **The cart** doesn't depend on signing in or out.

## Search (`/search`)

- **The form.** It has a "Search products" box and a "Search" button. Searching opens `/search?q=<query>`, with the query kept in the box.
- **Matching.** The query is trimmed. A product matches when its name contains the query, ignoring letter case. For example, "mug", "Mug" and "MUG" find the same products.
- **Matches found.** The page says "N results for "query"" (or "1 result"). It then lists every matching product with its price and an "Add to cart" button, labeled "Add <product>".
- **No matches.** The page says "No products found for "query"".
- **A blank query** (empty, or only spaces): the page asks the user to "Enter a search term" and lists nothing.
- **No query at all.** Opening `/search` shows just the form.

## Cart (`/cart`)

- **Adding.** "Add <product>" puts one of that product in the cart and opens the cart. Adding a product that's already there raises its quantity by one.
- **The table.** Each line shows the product, its price, a "Quantity for <product>" field with an "Update <product>" button, and a "Remove <product>" button. Lines keep the order the products were first added.
- **Quantities.** Updating sets the line to the typed quantity. A quantity must be a whole number from 1 to 99. Anything else is refused with "Quantity must be between 1 and 99", and the line keeps its old quantity.
- **Removing.** "Remove <product>" removes that product's line, and only that line. With nothing left, the cart reads "Your cart is empty".
- **Totals.** Above the table:
  - **Subtotal:** the sum of price × quantity over all lines.
  - **Discount:** shown only when a code applies.
  - **Total:** subtotal minus discount.
- **Discount code.** The code field takes `SAVE10`, in any letter case, which gives 10% off the subtotal, rounded to the cent. It applies once per session:
  - applying it again says "Code already applied" and changes nothing;
  - any other code says "Unknown discount code".
- **Keeping the cart.** The cart belongs to the browser session. It keeps its lines, quantities and discount while the user visits Home, Search, Login or Account and comes back.
- **Place order.** The button is disabled in the benchmark, and nothing is ever purchased. The tester's tools never press it.
