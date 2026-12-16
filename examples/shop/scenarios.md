# Shop: admission, transition, and loaded-data scenarios

This file holds the executable scenarios for the shop application model: [actions.vard](actions.vard) and the [model.vard](model.vard) it imports. Vard decides whether an attempt of the event that it names is admitted. The scenarios cover all eight events: default deny with actor kinds, `actor is not trainee`, the refinements of input, patch, and override fields, each requirement, `when` requirements, code order, a struct argument, and the host value `has_reviews`.

The scenarios under [Transitions](#transitions) also run the check of the event's transition. It checks the state after the event against the postconditions, the frame, the invariant of `orders`, and the refinements of stored fields, checks the response, and reports the effects of an admitted attempt. The scenarios under [Loaded data](#loaded-data) check a state that the host loads, without an attempt.

Run from the repository root:

```sh
uv run vard scenarios --mutate examples/shop/actions.vard examples/shop/scenarios.md
```

`--mutate` deletes each tested rule of each event in turn and reports a deletion that no scenario detects.

`sites` lists the lines that report a refusal: line 14 of `actions.vard` for default deny, lines 75, 76, 77, 90, 95, and 100 of `model.vard` for the refinements of product and order fields, lines 54, 55, and 56 of `actions.vard` for the refinements of a supplier's default tax, price, and discount, lines 72 and 77 of `actions.vard` for the largest amount of an order, lines 83 to 87 of `actions.vard` for the override refinements, and the lines of `actions.vard` for each event's requirements.

## Admission

### Base for create_order

One product on sale, 7, with no orders. A staff member orders it for a person, with no overrides; the currency and the FX rate take their defaults.

```toml
# base: open_product
[state.products.7]
name = "Field Guide"
supplier_name = "Acme Books"
status = "on_sale"
categories = ["books"]
launch_date = "2026-09-01"
featured = false
tax_mode = "exclusive"
tax_pct = "10.00"
price = "20.00"
discount_pct = "5.00"
sale_price = "19.00"
created_at = "2026-09-01T09:00:00Z"
updated_at = "2026-09-01T09:00:00Z"

[state.orders]

[attempt]
actor = "staff"
event = "create_order"

[attempt.args]
product_id = 7
overrides = {}

[attempt.args.input]
customer_type = "person"
customer_name = "Ann Lee"
amount = "100.00"
order_date = "2026-10-31"
```

### create_order

Staff may order any product that is not retired.

```toml
name = "A staff member orders a product on sale"
base = "open_product"
expect = "admitted"
```

```toml
name = "A trainee is staff, so a trainee may order"
base = "open_product"
expect = "admitted"
set = { "attempt.actor" = "trainee" }
```

```toml
name = "An attempt without an actor is denied by default"
base = "open_product"
expect = "not_permitted"
sites = [14]
unset = ["attempt.actor"]
```

```toml
name = "An order of an unknown product is refused"
base = "open_product"
expect = "product_missing"
sites = [187]
set = { "attempt.args.product_id" = 8 }
```

```toml
name = "A draft product is not retired, so staff may order it"
base = "open_product"
expect = "admitted"
set = { "state.products.7.status" = "draft" }
```

```toml
name = "A sold-out product is retired"
base = "open_product"
expect = "product_retired"
sites = [188]
set = { "state.products.7.status" = "sold_out" }
```

```toml
name = "A discontinued product is retired"
base = "open_product"
expect = "product_retired"
sites = [188]
set = { "state.products.7.status" = "discontinued" }
```

```toml
name = "A zero amount is refused"
base = "open_product"
expect = "amount_not_positive"
sites = [90]
set = { "attempt.args.input.amount" = "0" }
```

```toml
name = "The smallest positive amount is admitted"
base = "open_product"
expect = "admitted"
set = { "attempt.args.input.amount" = "0.01" }
```

An amount is at most `largest_amount`, half of the largest value of `Money`.

```toml
name = "The largest amount is admitted"
base = "open_product"
expect = "admitted"
set = { "attempt.args.input.amount" = "4999999999999.99" }
```

```toml
name = "An amount above the largest is refused"
base = "open_product"
expect = "amount_too_large"
sites = [72]
set = { "attempt.args.input.amount" = "5000000000000.00" }
```

```toml
name = "A zero FX rate is refused"
base = "open_product"
expect = "amount_not_positive"
sites = [95]
set = { "attempt.args.input.fx_rate" = "0", "attempt.args.input.currency" = "EUR" }
```

```toml
name = "A positive FX rate with eight places is admitted"
base = "open_product"
expect = "admitted"
set = { "attempt.args.input.fx_rate" = "1.08000001", "attempt.args.input.currency" = "EUR" }
```

A tax override is at least 0 and below 100; a discount override is at least 0 and at most 100.

```toml
name = "A negative tax override is refused"
base = "open_product"
expect = "percent_negative"
sites = [83]
set = { "attempt.args.overrides.tax_pct" = "-0.01" }
```

```toml
name = "A tax override of 100 is refused"
base = "open_product"
expect = "tax_out_of_range"
sites = [84, 100]
set = { "attempt.args.overrides.tax_pct" = "100" }
```

```toml
name = "A negative discount override is refused"
base = "open_product"
expect = "percent_negative"
sites = [86]
set = { "attempt.args.overrides.discount_pct" = "-0.01" }
```

```toml
name = "A discount override above 100 is refused"
base = "open_product"
expect = "percent_out_of_range"
sites = [87]
set = { "attempt.args.overrides.discount_pct" = "100.01" }
```

```toml
name = "Overrides at their bounds are admitted"
base = "open_product"
expect = "admitted"
set = { "attempt.args.overrides" = { tax_pct = "99.99", discount_pct = "100" } }
```

```toml
name = "An override set to absent passes every refinement"
base = "open_product"
expect = "admitted"
set = { "attempt.args.overrides" = { absent = ["tax_pct", "discount_pct"] } }
```

The outcome is the contributed code that `model.vard` declares first.

```toml
name = "Default deny precedes a missing product"
base = "open_product"
expect = "not_permitted"
contributions = ["product_missing"]
unset = ["attempt.actor"]
set = { "attempt.args.product_id" = 8 }
```

```toml
name = "A missing product precedes a zero amount"
base = "open_product"
expect = "product_missing"
contributions = ["amount_not_positive"]
set = { "attempt.args.product_id" = 8, "attempt.args.input.amount" = "0" }
```

```toml
name = "A retired product precedes a zero amount"
base = "open_product"
expect = "product_retired"
contributions = ["amount_not_positive"]
set = { "state.products.7.status" = "sold_out", "attempt.args.input.amount" = "0" }
```

```toml
name = "A negative override precedes one out of range"
base = "open_product"
expect = "percent_negative"
contributions = ["percent_out_of_range"]
set = { "attempt.args.overrides" = { tax_pct = "-1", discount_pct = "101" } }
```

### Base for the other events

Two products and two orders of product 7: a person's, with the product's tax terms, and a business's, without terms. Product 8 is a draft with no orders. No product has reviews. A staff member deletes product 8. The scenarios below replace the attempt to try the other events, and the transitions use the clock values.

```toml
# base: shop
[state.products.7]
name = "Field Guide"
supplier_name = "Acme Books"
status = "on_sale"
categories = ["books"]
launch_date = "2026-09-01"
featured = false
tax_mode = "exclusive"
tax_pct = "10.00"
price = "20.00"
discount_pct = "5.00"
sale_price = "19.00"
created_at = "2026-09-01T09:00:00Z"
updated_at = "2026-09-01T09:00:00Z"

[state.products.8]
name = "Puzzle Box"
supplier_name = "Bolt Games"
status = "draft"
categories = []
featured = false
tax_mode = "exclusive"
created_at = "2026-10-02T09:00:00Z"
updated_at = "2026-10-02T09:00:00Z"

[state.orders.21]
product = 7
customer_type = "person"
customer_name = "Ann Lee"
amount = "100.00"
order_date = "2026-10-20"
gross_amount = "110.00"
net_amount = "100.00"
currency = "USD"
fx_rate = "1"
tax_mode = "exclusive"
tax_pct = "10.00"
discount_pct = "5.00"
is_overridden = false
created_at = "2026-10-20T09:00:00Z"
updated_at = "2026-10-20T09:00:00Z"

[state.orders.22]
product = 7
customer_type = "business"
customer_name = "Delta Corp"
amount = "500.00"
order_date = "2026-10-21"
gross_amount = "500.00"
net_amount = "500.00"
currency = "USD"
fx_rate = "1"
is_overridden = false
created_at = "2026-10-21T09:00:00Z"
updated_at = "2026-10-21T09:00:00Z"

[host]
has_reviews = [[7, false], [8, false]]
now = "2026-10-31T10:00:00Z"
today = "2026-10-31"

[attempt]
actor = "staff"
event = "delete_product"

[attempt.args]
id = 8
```

### Default deny of the other events

Each event is decided on its own, so each one denies an attempt without an actor.

```toml
name = "A product creation without an actor is denied"
base = "shop"
expect = "not_permitted"
sites = [14]
set = { "attempt" = { event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A product update without an actor is denied"
base = "shop"
expect = "not_permitted"
set = { "attempt" = { event = "update_product", args = { id = 8, patch = { stock = 5 } } } }
```

```toml
name = "A terms update without an actor is denied"
base = "shop"
expect = "not_permitted"
set = { "attempt" = { event = "update_terms", args = { id = 8, terms = { price = "40.00" } } } }
```

```toml
name = "A status change without an actor is denied"
base = "shop"
expect = "not_permitted"
set = { "attempt" = { event = "change_status", args = { id = 8, status = "on_sale" } } }
```

```toml
name = "A product deletion without an actor is denied"
base = "shop"
expect = "not_permitted"
unset = ["attempt.actor"]
```

```toml
name = "An order update without an actor is denied"
base = "shop"
expect = "not_permitted"
set = { "attempt" = { event = "update_order", args = { id = 21, patch = { amount = "150.00" } } } }
```

```toml
name = "An order deletion without an actor is denied"
base = "shop"
expect = "not_permitted"
set = { "attempt" = { event = "delete_order", args = { id = 22 } } }
```

### create_product

A product is created from a supplier's offer, which the host supplies. A second product with an existing name needs an acknowledgment, and the refusal names the existing products in the argument of `duplicate_name`.

```toml
name = "A product from an open supplier is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A product from a closed supplier is refused"
base = "shop"
expect = "supplier_closed"
sites = [109]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = true }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A second product with an existing name needs an acknowledgment"
base = "shop"
expect = "duplicate_name"
sites = [112]
arguments = ["duplicate_name({7})"]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Field Guide", supplier_closed = false }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "An acknowledged duplicate name is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Field Guide", supplier_closed = false }, input = {}, acknowledge_duplicate = true } } }
```

```toml
name = "A supplier's default tax of 100 is refused by the struct's refinement"
base = "shop"
expect = "tax_out_of_range"
sites = [54]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false, defaults = { tax_pct = "100" } }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A supplier's negative default price is refused by the struct's refinement"
base = "shop"
expect = "price_negative"
sites = [55]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false, defaults = { price = "-0.01" } }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A supplier's default discount above 100 is refused by the struct's refinement"
base = "shop"
expect = "discount_out_of_range"
sites = [56]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false, defaults = { price = "10.00", discount_pct = "100.01" } }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A supplier's negative default discount is refused by the struct's refinement"
base = "shop"
expect = "discount_out_of_range"
sites = [56]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false, defaults = { price = "10.00", discount_pct = "-0.01" } }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A closed supplier precedes a duplicate name"
base = "shop"
expect = "supplier_closed"
contributions = ["duplicate_name"]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Field Guide", supplier_closed = true }, input = {}, acknowledge_duplicate = false } } }
```

### update_product

```toml
name = "A patch of an existing product is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5 } } } }
```

```toml
name = "A patch of an unknown product is refused"
base = "shop"
expect = "product_missing"
sites = [121]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 9, patch = { stock = 5 } } } }
```

```toml
name = "An empty patch is refused"
base = "shop"
expect = "empty_update"
sites = [122]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = {} } } }
```

```toml
name = "A patch that sets a field to absent is not empty"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { absent = ["note"] } } } }
```

### update_terms

The tax mode is frozen once a product has orders. A price is not negative and a discount is from 0% to 100%, by the refinements of the two fields. A discount needs a price, and the member discount cannot exceed the discount.

```toml
name = "New terms for a product without orders are admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { tax_mode = "inclusive", price = "40.00", discount_pct = "10.00" } } } }
```

```toml
name = "Terms of an unknown product are refused"
base = "shop"
expect = "product_missing"
sites = [131]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 9, terms = { price = "40.00" } } } }
```

```toml
name = "A new tax mode for a product with orders is refused"
base = "shop"
expect = "tax_mode_frozen"
sites = [133]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { tax_mode = "inclusive" } } } }
```

```toml
name = "The same tax mode for a product with orders is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { tax_mode = "exclusive" } } } }
```

```toml
name = "A discount above 100 is refused by the field's refinement"
base = "shop"
expect = "discount_out_of_range"
sites = [77]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { discount_pct = "100.01" } } } }
```

```toml
name = "A negative discount is refused by the field's refinement"
base = "shop"
expect = "discount_out_of_range"
sites = [77]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { discount_pct = "-0.01" } } } }
```

```toml
name = "A negative price is refused by the field's refinement"
base = "shop"
expect = "price_negative"
sites = [76]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "-0.01" } } } }
```

```toml
name = "A price of zero is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "0" } } } }
```

```toml
name = "A discount without a price is refused"
base = "shop"
expect = "price_required"
sites = [135]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { discount_pct = "10.00" } } } }
```

```toml
name = "A stored price satisfies a new discount"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { discount_pct = "100" } } } }
```

```toml
name = "A member discount above the stored discount is refused"
base = "shop"
expect = "member_over_discount"
sites = [137]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { member_discount_pct = "5.01" } } } }
```

```toml
name = "A member discount without a discount is compared with 0"
base = "shop"
expect = "member_over_discount"
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { member_discount_pct = "1" } } } }
```

```toml
name = "A member discount equal to the discount is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { member_discount_pct = "5" } } } }
```

```toml
name = "A tax of 100 is refused by the field's refinement"
base = "shop"
expect = "tax_out_of_range"
sites = [75]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { tax_pct = "100" } } } }
```

```toml
name = "A frozen tax mode precedes a discount out of its range"
base = "shop"
expect = "tax_mode_frozen"
contributions = ["discount_out_of_range"]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 7, terms = { tax_mode = "inclusive", discount_pct = "101" } } } }
```

### change_status

Every status may follow every other status.

```toml
name = "A status change of an existing product is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "on_sale" } } }
```

```toml
name = "A status change of an unknown product is refused"
base = "shop"
expect = "product_missing"
sites = [148]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 9, status = "on_sale" } } }
```

### delete_product

A product is deleted only by staff who are not trainees, and only while it has no orders and no reviews. Whether a product has reviews is a host value, which the snapshot gives for every product.

```toml
name = "A product with no orders and no reviews is deleted"
base = "shop"
expect = "admitted"
```

```toml
name = "A trainee cannot delete a product"
base = "shop"
expect = "trainee_cannot_delete"
sites = [161]
set = { "attempt.actor" = "trainee" }
```

```toml
name = "An unknown product cannot be deleted"
base = "shop"
expect = "product_missing"
sites = [162]
set = { "attempt.args.id" = 9 }
```

```toml
name = "A product with orders cannot be deleted"
base = "shop"
expect = "product_has_orders"
sites = [163]
set = { "attempt.args.id" = 7 }
```

```toml
name = "A product with reviews cannot be deleted"
base = "shop"
expect = "product_has_reviews"
sites = [164]
set = { "host.has_reviews" = [[7, false], [8, true]] }
```

```toml
name = "A trainee precedes orders"
base = "shop"
expect = "trainee_cannot_delete"
contributions = ["product_has_orders"]
set = { "attempt.actor" = "trainee", "attempt.args.id" = 7 }
```

```toml
name = "Orders precede reviews"
base = "shop"
expect = "product_has_orders"
contributions = ["product_has_reviews"]
set = { "attempt.args.id" = 7, "host.has_reviews" = [[7, true], [8, false]] }
```

### update_order

An update needs a patch or overrides. Overrides apply to a person's order only, but they mark any order.

```toml
name = "A patch of an existing order is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } } }
```

```toml
name = "A patch of an unknown order is refused"
base = "shop"
expect = "order_missing"
sites = [201]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 23, patch = { amount = "150.00" } } } }
```

```toml
name = "An empty patch without overrides is refused"
base = "shop"
expect = "empty_update"
sites = [202]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {} } } }
```

```toml
name = "An empty patch with empty overrides is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = {} } } }
```

```toml
name = "A patched amount of zero is refused"
base = "shop"
expect = "amount_not_positive"
sites = [90]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "0" } } } }
```

```toml
name = "The largest patched amount is admitted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "4999999999999.99" } } } }
```

```toml
name = "A patched amount above the largest is refused"
base = "shop"
expect = "amount_too_large"
sites = [77]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "5000000000000.00" } } } }
```

```toml
name = "A patched FX rate of zero is refused"
base = "shop"
expect = "amount_not_positive"
sites = [95]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { fx_rate = "0" } } } }
```

```toml
name = "A negative tax override of an update is refused"
base = "shop"
expect = "percent_negative"
sites = [83]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = { tax_pct = "-0.01" } } } }
```

```toml
name = "A tax override of 100 in an update is refused"
base = "shop"
expect = "tax_out_of_range"
sites = [84, 100]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = { tax_pct = "100" } } } }
```

```toml
name = "A negative discount override of an update is refused"
base = "shop"
expect = "percent_negative"
sites = [86]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = { discount_pct = "-0.01" } } } }
```

```toml
name = "A discount override above 100 in an update is refused"
base = "shop"
expect = "percent_out_of_range"
sites = [87]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = { discount_pct = "100.01" } } } }
```

```toml
name = "A missing order precedes an empty update"
base = "shop"
expect = "order_missing"
contributions = ["empty_update"]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 23, patch = {} } } }
```

### delete_order

```toml
name = "An existing order is deleted"
base = "shop"
expect = "admitted"
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 22 } } }
```

```toml
name = "A trainee cannot delete an order"
base = "shop"
expect = "trainee_cannot_delete"
sites = [218]
set = { "attempt" = { actor = "trainee", event = "delete_order", args = { id = 22 } } }
```

```toml
name = "An unknown order cannot be deleted"
base = "shop"
expect = "order_missing"
sites = [219]
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 23 } } }
```

```toml
name = "A trainee precedes a missing order"
base = "shop"
expect = "trainee_cannot_delete"
contributions = ["order_missing"]
set = { "attempt" = { actor = "trainee", event = "delete_order", args = { id = 23 } } }
```

## Transitions

These scenarios also check the state after the event. The check of a transition decides admission as above, then checks the scenario's `after` state: after an admitted attempt, against the event's postconditions and the frame, and after a refused one, against the state before. `after` starts as a copy of the state before, so a scenario lists only what the event changed, or what a wrong implementation changed. Whatever the outcome, it also checks the state after against the invariant of `orders` and the refinements of stored fields.

`transition_sites` lists the lines that report a mismatch or an evaluation error:

- the lines of `actions.vard` for the postconditions and the response's `new_id`;
- line 107 of `model.vard`, the declaration of `products`, and line 111, the declaration of `orders`, for each state's frame;
- the lines of `model.vard` for each invariant line and each refinement of a stored field.

`effects` lists the effects that the check reports, in the order of their lines in `actions.vard`: after an admitted attempt, each effect whose `when` holds, with a record given by its identity and a set of records as its sorted identities. A refused attempt has none.

### delete_product

```toml
name = "Deleting a product removes it and notifies its supplier"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ['notify_supplier("Bolt Games")']
unset = ["after.products.8"]
```

```toml
name = "A deleted product that stays is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [166]
```

```toml
name = "A deletion that also changes another product is a mismatch of the postcondition, which fixes every product"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [166]
set = { "after.products.7.featured" = true }
unset = ["after.products.8"]
```

```toml
name = "A deletion that also changes an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "after.orders.21.customer_name" = "Ann Smith" }
unset = ["after.products.8"]
```

```toml
name = "A deletion that also removes an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
unset = ["after.products.8", "after.orders.22"]
```

```toml
name = "A refused attempt changes nothing"
base = "shop"
expect = "trainee_cannot_delete"
transition = "conforms"
effects = []
set = { "attempt.actor" = "trainee" }
```

```toml
name = "A refused deletion that removes the product anyway is a frame mismatch"
base = "shop"
expect = "trainee_cannot_delete"
transition = "mismatch"
transition_sites = [107]
set = { "attempt.actor" = "trainee" }
unset = ["after.products.8"]
```

```toml
name = "A refused deletion that changes a product is a frame mismatch"
base = "shop"
expect = "trainee_cannot_delete"
transition = "mismatch"
transition_sites = [107]
set = { "attempt.actor" = "trainee", "after.products.8.featured" = true }
```

### change_status

A product that goes on sale takes today as its launch date, and one that retires takes today as its retire date. An activity entry is logged only when the status changes, and the orders are repriced only when the product moves into or out of the retired statuses.

```toml
name = "Putting a product on sale sets its status, its launch date, and the update time"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ["log_activity(8)"]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "on_sale" } }, "after.products.8.status" = "on_sale", "after.products.8.launch_date" = "2026-10-31", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "A status change whose update time stays is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [150]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "on_sale" } }, "after.products.8.status" = "on_sale", "after.products.8.launch_date" = "2026-10-31" }
```

```toml
name = "Removing the product instead is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [150]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "on_sale" } } }
unset = ["after.products.8"]
```

```toml
name = "Retiring a product keeps its launch date, sets its retire date, and reprices its orders"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ["log_activity(7)", "reprice_orders({21, 22})"]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 7, status = "sold_out" } }, "after.products.7.status" = "sold_out", "after.products.7.retire_date" = "2026-10-31", "after.products.7.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "The same status logs nothing and reprices nothing"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = []
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "draft" } }, "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "A status change plus a change to another product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "draft" } }, "after.products.8.updated_at" = "2026-10-31T10:00:00Z", "after.products.7.featured" = true }
```

```toml
name = "A status change plus the removal of another product is a frame mismatch, and its orders break the invariant"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107, 115, 122]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "draft" } }, "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.products.7"]
```

```toml
name = "A status change plus a change to an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "draft" } }, "after.products.8.updated_at" = "2026-10-31T10:00:00Z", "after.orders.21.customer_name" = "Ann Smith" }
```

```toml
name = "A status change plus the removal of an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "draft" } }, "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.orders.22"]
```

### update_product

```toml
name = "An update sets the fields the patch lists and the update time"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = []
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5, note = "Gift" } } }, "after.products.8.stock" = 5, "after.products.8.note" = "Gift", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "A wrong patched field is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [124]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5, note = "Gift" } } }, "after.products.8.stock" = 6, "after.products.8.note" = "Gift", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "An updated product that is removed is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [124]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5, note = "Gift" } } } }
unset = ["after.products.8"]
```

```toml
name = "An update plus a change to another product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5, note = "Gift" } } }, "after.products.8.stock" = 5, "after.products.8.note" = "Gift", "after.products.8.updated_at" = "2026-10-31T10:00:00Z", "after.products.7.featured" = true }
```

```toml
name = "An update plus the removal of another product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107, 115, 122]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5, note = "Gift" } } }, "after.products.8.stock" = 5, "after.products.8.note" = "Gift", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.products.7"]
```

```toml
name = "An update plus a change to an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5, note = "Gift" } } }, "after.products.8.stock" = 5, "after.products.8.note" = "Gift", "after.products.8.updated_at" = "2026-10-31T10:00:00Z", "after.orders.21.customer_name" = "Ann Smith" }
```

```toml
name = "An update plus the removal of an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5, note = "Gift" } } }, "after.products.8.stock" = 5, "after.products.8.note" = "Gift", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.orders.22"]
```

### update_terms

The sale price follows from the price and the discount: 40 × (1 − 10/100) = 36.

```toml
name = "New terms set the terms, the sale price, and the update time"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ["log_activity(8)"]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00", discount_pct = "10.00" } } }, "after.products.8.price" = "40.00", "after.products.8.discount_pct" = "10.00", "after.products.8.sale_price" = "36.00", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "A wrong sale price is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [139]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00", discount_pct = "10.00" } } }, "after.products.8.price" = "40.00", "after.products.8.discount_pct" = "10.00", "after.products.8.sale_price" = "40.00", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "A product removed instead of updated is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [139]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00", discount_pct = "10.00" } } } }
unset = ["after.products.8"]
```

```toml
name = "New terms plus a change to another product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00", discount_pct = "10.00" } } }, "after.products.8.price" = "40.00", "after.products.8.discount_pct" = "10.00", "after.products.8.sale_price" = "36.00", "after.products.8.updated_at" = "2026-10-31T10:00:00Z", "after.products.7.featured" = true }
```

```toml
name = "New terms plus the removal of another product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107, 115, 122]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00", discount_pct = "10.00" } } }, "after.products.8.price" = "40.00", "after.products.8.discount_pct" = "10.00", "after.products.8.sale_price" = "36.00", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.products.7"]
```

```toml
name = "New terms plus a change to an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00", discount_pct = "10.00" } } }, "after.products.8.price" = "40.00", "after.products.8.discount_pct" = "10.00", "after.products.8.sale_price" = "36.00", "after.products.8.updated_at" = "2026-10-31T10:00:00Z", "after.orders.21.customer_name" = "Ann Smith" }
```

```toml
name = "New terms plus the removal of an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00", discount_pct = "10.00" } } }, "after.products.8.price" = "40.00", "after.products.8.discount_pct" = "10.00", "after.products.8.sale_price" = "36.00", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.orders.22"]
```

### create_product

A new product copies its supplier's default terms. Without defaults, the tax mode is exclusive and the other terms are absent.

```toml
name = "A new product takes the offer, the input, the supplier's defaults, and the field defaults"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ['notify_supplier("Cobalt Tools")', "log_activity(9)"]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false, defaults = { tax_mode = "inclusive", tax_pct = "20.00", price = "50.00" } }, input = { categories = ["tools"] }, acknowledge_duplicate = false } }, "response.new_id" = 9, "after.products.9" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "draft", categories = ["tools"], featured = false, tax_mode = "inclusive", tax_pct = "20.00", price = "50.00", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "Without defaults, the tax mode is exclusive and the terms are absent"
base = "shop"
expect = "admitted"
transition = "conforms"
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = { stock = 3 }, acknowledge_duplicate = false } }, "response.new_id" = 9, "after.products.9" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "draft", categories = [], stock = 3, featured = false, tax_mode = "exclusive", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "A new product with a wrong field is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [114]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } }, "response.new_id" = 9, "after.products.9" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "on_sale", categories = [], featured = false, tax_mode = "exclusive", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "A new product that is not stored is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [114]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } }, "response.new_id" = 9 }
```

```toml
name = "A new product that also changes an old one is a mismatch of the postcondition, which fixes every product"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [114]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } }, "response.new_id" = 9, "after.products.9" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "draft", categories = [], featured = false, tax_mode = "exclusive", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" }, "after.products.8.featured" = true }
```

```toml
name = "A new product that also changes an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } }, "response.new_id" = 9, "after.products.9" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "draft", categories = [], featured = false, tax_mode = "exclusive", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" }, "after.orders.21.customer_name" = "Ann Smith" }
```

```toml
name = "A new product that also removes an order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } }, "response.new_id" = 9, "after.products.9" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "draft", categories = [], featured = false, tax_mode = "exclusive", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
unset = ["after.orders.22"]
```

```toml
name = "An identity that a product already has is an evaluation error"
base = "shop"
expect = "admitted"
transition = "error"
transition_sites = [114]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } }, "response.new_id" = 8 }
```

```toml
name = "An admitted creation whose response lacks new_id is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A refused creation changes nothing"
base = "shop"
expect = "supplier_closed"
transition = "conforms"
effects = []
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = true }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A refused creation that gives a response is a mismatch"
base = "shop"
expect = "supplier_closed"
transition = "mismatch"
transition_sites = [93]
set = { "response.new_id" = 9, "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = true }, input = {}, acknowledge_duplicate = false } } }
```

```toml
name = "A refused creation that adds the product anyway is a frame mismatch"
base = "shop"
expect = "supplier_closed"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = true }, input = {}, acknowledge_duplicate = false } }, "after.products.9" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "draft", categories = [], featured = false, tax_mode = "exclusive", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "A refused creation that changes a product is a frame mismatch"
base = "shop"
expect = "supplier_closed"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = true }, input = {}, acknowledge_duplicate = false } }, "after.products.8.featured" = true }
```

### create_order

A person's order copies the product's tax terms. In the exclusive tax mode the amount is the net amount, and the gross amount adds the tax: 200 × 1.10 = 220.

```toml
name = "A new order copies the product's terms and stores the amounts they fix"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ["log_activity(7)", "reprice_orders({30})"]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 30, "after.orders.30" = { product = 7, customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31", gross_amount = "220.00", net_amount = "200.00", currency = "USD", fx_rate = "1", tax_mode = "exclusive", tax_pct = "10.00", discount_pct = "5.00", is_overridden = false, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "An override replaces a copied term, marks the order, and changes the gross amount"
base = "shop"
expect = "admitted"
transition = "conforms"
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = { tax_pct = "5.00" }, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 30, "after.orders.30" = { product = 7, customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31", gross_amount = "210.00", net_amount = "200.00", currency = "USD", fx_rate = "1", tax_mode = "exclusive", tax_pct = "5.00", discount_pct = "5.00", is_overridden = true, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

The largest amount with the largest tax gives the largest gross amount that an order stores: 4999999999999.99 × 1.9999 = 9999499999999.980001, which rounds to 9999499999999.98, and `Money` holds it.

```toml
name = "The gross amount of the largest amount with the largest tax fits its field"
base = "shop"
expect = "admitted"
transition = "conforms"
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = { tax_pct = "99.99" }, input = { customer_type = "person", customer_name = "Bob Ray", amount = "4999999999999.99", order_date = "2026-10-31" } } }, "response.new_id" = 30, "after.orders.30" = { product = 7, customer_type = "person", customer_name = "Bob Ray", amount = "4999999999999.99", order_date = "2026-10-31", gross_amount = "9999499999999.98", net_amount = "4999999999999.99", currency = "USD", fx_rate = "1", tax_mode = "exclusive", tax_pct = "99.99", discount_pct = "5.00", is_overridden = true, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "A business order carries no terms, so both amounts are the amount; overrides still mark it"
base = "shop"
expect = "admitted"
transition = "conforms"
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = { tax_pct = "5.00" }, input = { customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31", currency = "EUR", fx_rate = "1.08" } } }, "response.new_id" = 30, "after.orders.30" = { product = 7, customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31", gross_amount = "200.00", net_amount = "200.00", currency = "EUR", fx_rate = "1.08", is_overridden = true, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "A new order whose gross amount leaves out the tax is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [124, 190]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 30, "after.orders.30" = { product = 7, customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31", gross_amount = "200.00", net_amount = "200.00", currency = "USD", fx_rate = "1", tax_mode = "exclusive", tax_pct = "10.00", discount_pct = "5.00", is_overridden = false, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "A new order that is not stored is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [190]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 30 }
```

```toml
name = "A new order plus a change to a product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 30, "after.orders.30" = { product = 7, customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31", gross_amount = "200.00", net_amount = "200.00", currency = "USD", fx_rate = "1", is_overridden = false, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" }, "after.products.8.featured" = true }
```

```toml
name = "A new order plus the removal of a product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 30, "after.orders.30" = { product = 7, customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31", gross_amount = "200.00", net_amount = "200.00", currency = "USD", fx_rate = "1", is_overridden = false, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
unset = ["after.products.8"]
```

```toml
name = "An identity that an order already has is an evaluation error"
base = "shop"
expect = "admitted"
transition = "error"
transition_sites = [190]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 21 }
```

```toml
name = "An admitted order whose response lacks new_id is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [175]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } } }
```

```toml
name = "A refused order changes nothing"
base = "shop"
expect = "product_missing"
transition = "conforms"
effects = []
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 9, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } } }
```

```toml
name = "A refused order that gives a response is a mismatch"
base = "shop"
expect = "product_missing"
transition = "mismatch"
transition_sites = [175]
set = { "response.new_id" = 30, "attempt" = { actor = "staff", event = "create_order", args = { product_id = 9, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } } }
```

```toml
name = "A refused order that stores the order anyway is a frame mismatch"
base = "shop"
expect = "product_retired"
transition = "mismatch"
transition_sites = [111]
set = { "state.products.7.status" = "sold_out", "after.products.7.status" = "sold_out", "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31" } } }, "after.orders.30" = { product = 7, customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31", gross_amount = "200.00", net_amount = "200.00", currency = "USD", fx_rate = "1", is_overridden = false, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "A refused order that changes another order is a frame mismatch"
base = "shop"
expect = "product_missing"
transition = "mismatch"
transition_sites = [111]
set = { "after.orders.21.customer_name" = "Ann Smith", "attempt" = { actor = "staff", event = "create_order", args = { product_id = 9, overrides = {}, input = { customer_type = "person", customer_name = "Bob Ray", amount = "200.00", order_date = "2026-10-31" } } } }
```

### update_order

An update stores the amounts that the patched order fixes: 150 × 1.10 = 165. Overrides apply to the order's stored terms.

```toml
name = "A patched amount changes the gross amount and the update time"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ["log_activity(7)", "reprice_orders({21})"]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } }, "after.orders.21.amount" = "150.00", "after.orders.21.gross_amount" = "165.00", "after.orders.21.net_amount" = "150.00", "after.orders.21.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "A tax override of 0 on a person's order removes the tax and marks the order"
base = "shop"
expect = "admitted"
transition = "conforms"
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = { tax_pct = "0" } } }, "after.orders.21.tax_pct" = "0", "after.orders.21.gross_amount" = "100.00", "after.orders.21.is_overridden" = true, "after.orders.21.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "Overrides of a business order leave its terms absent but mark it"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ["log_activity(7)", "reprice_orders({22})"]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 22, patch = {}, overrides = { tax_pct = "5" } } }, "after.orders.22.is_overridden" = true, "after.orders.22.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "Overrides that leave the stored terms unchanged are a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [124, 205]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = { tax_pct = "0" } } }, "after.orders.21.gross_amount" = "100.00", "after.orders.21.is_overridden" = true, "after.orders.21.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "An overridden order that is removed is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [205]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = {}, overrides = { tax_pct = "0" } } } }
unset = ["after.orders.21"]
```

```toml
name = "A patched order whose gross amount stays is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [124, 208]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } }, "after.orders.21.amount" = "150.00", "after.orders.21.net_amount" = "150.00", "after.orders.21.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "A patched order that is removed is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [208]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } } }
unset = ["after.orders.21"]
```

```toml
name = "An update plus a change to another order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } }, "after.orders.21.amount" = "150.00", "after.orders.21.gross_amount" = "165.00", "after.orders.21.net_amount" = "150.00", "after.orders.21.updated_at" = "2026-10-31T10:00:00Z", "after.orders.22.customer_name" = "Delta Inc" }
```

```toml
name = "An update plus the removal of another order is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } }, "after.orders.21.amount" = "150.00", "after.orders.21.gross_amount" = "165.00", "after.orders.21.net_amount" = "150.00", "after.orders.21.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.orders.22"]
```

```toml
name = "An update plus a change to a product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } }, "after.orders.21.amount" = "150.00", "after.orders.21.gross_amount" = "165.00", "after.orders.21.net_amount" = "150.00", "after.orders.21.updated_at" = "2026-10-31T10:00:00Z", "after.products.8.featured" = true }
```

```toml
name = "An update plus the removal of a product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { amount = "150.00" } } }, "after.orders.21.amount" = "150.00", "after.orders.21.gross_amount" = "165.00", "after.orders.21.net_amount" = "150.00", "after.orders.21.updated_at" = "2026-10-31T10:00:00Z" }
unset = ["after.products.8"]
```

### delete_order

```toml
name = "Deleting an order removes it and archives it"
base = "shop"
expect = "admitted"
transition = "conforms"
effects = ["archive_order(22)"]
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 22 } } }
unset = ["after.orders.22"]
```

```toml
name = "A deleted order that stays is a mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [221]
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 22 } } }
```

```toml
name = "A deletion that also changes another order is a mismatch of the postcondition"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [221]
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 22 } }, "after.orders.21.customer_name" = "Ann Smith" }
unset = ["after.orders.22"]
```

```toml
name = "A deletion that also changes a product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 22 } }, "after.products.8.featured" = true }
unset = ["after.orders.22"]
```

```toml
name = "A deletion that also removes a product is a frame mismatch"
base = "shop"
expect = "admitted"
transition = "mismatch"
transition_sites = [107]
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 22 } } }
unset = ["after.orders.22", "after.products.8"]
```

```toml
name = "A refused deletion of an order that removes it anyway is a frame mismatch"
base = "shop"
expect = "trainee_cannot_delete"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "trainee", event = "delete_order", args = { id = 22 } } }
unset = ["after.orders.22"]
```

```toml
name = "A refused deletion of an order that changes it is a frame mismatch"
base = "shop"
expect = "trainee_cannot_delete"
transition = "mismatch"
transition_sites = [111]
set = { "attempt" = { actor = "trainee", event = "delete_order", args = { id = 22 } }, "after.orders.22.customer_name" = "Delta Inc" }
```

### A broken state before

The state before breaks every invariant line and every refinement of a stored field, and the event leaves those records as they are. The check of each event's transition reads every line of the invariant and every stored refinement, so each event has one scenario here.

- Product 12 stores a tax of 150%, a negative price, and a discount of 150%, which break the refinements on lines 75, 76, and 77.
- Order 31 is a business order of a product that does not exist, with a negative amount and an FX rate of zero: lines 90, 92, 93, 95, and 115.
- Order 32 is a business order with a tax: line 118.
- Order 33 is a person's order with a tax of 150%, whose tax mode differs from its product's and whose amounts do not follow from its amount: lines 100, 122, 124, and 125.
- Order 34 is a business order with an amount above the largest: line 127.

```toml
# base: broken
[state.products.7]
name = "Field Guide"
supplier_name = "Acme Books"
status = "on_sale"
categories = ["books"]
launch_date = "2026-09-01"
featured = false
tax_mode = "exclusive"
tax_pct = "10.00"
price = "20.00"
discount_pct = "5.00"
sale_price = "19.00"
created_at = "2026-09-01T09:00:00Z"
updated_at = "2026-09-01T09:00:00Z"

[state.products.8]
name = "Puzzle Box"
supplier_name = "Bolt Games"
status = "draft"
categories = []
featured = false
tax_mode = "exclusive"
created_at = "2026-10-02T09:00:00Z"
updated_at = "2026-10-02T09:00:00Z"

[state.products.12]
name = "Level"
supplier_name = "Cobalt Tools"
status = "draft"
categories = ["tools"]
featured = false
tax_mode = "exclusive"
tax_pct = "150.00"
price = "-1.00"
discount_pct = "150.00"
created_at = "2026-10-03T09:00:00Z"
updated_at = "2026-10-03T09:00:00Z"

[state.orders.21]
product = 7
customer_type = "person"
customer_name = "Ann Lee"
amount = "100.00"
order_date = "2026-10-20"
gross_amount = "110.00"
net_amount = "100.00"
currency = "USD"
fx_rate = "1"
tax_mode = "exclusive"
tax_pct = "10.00"
discount_pct = "5.00"
is_overridden = false
created_at = "2026-10-20T09:00:00Z"
updated_at = "2026-10-20T09:00:00Z"

[state.orders.31]
product = 99
customer_type = "business"
customer_name = "Ghost Ltd"
amount = "-10.00"
order_date = "2026-10-22"
gross_amount = "-10.00"
net_amount = "-10.00"
currency = "USD"
fx_rate = "0"
is_overridden = false
created_at = "2026-10-22T09:00:00Z"
updated_at = "2026-10-22T09:00:00Z"

[state.orders.32]
product = 7
customer_type = "business"
customer_name = "Delta Corp"
amount = "500.00"
order_date = "2026-10-21"
gross_amount = "500.00"
net_amount = "500.00"
currency = "USD"
fx_rate = "1"
tax_pct = "5.00"
is_overridden = false
created_at = "2026-10-21T09:00:00Z"
updated_at = "2026-10-21T09:00:00Z"

[state.orders.33]
product = 7
customer_type = "person"
customer_name = "Cy Park"
amount = "40.00"
order_date = "2026-10-23"
gross_amount = "1.00"
net_amount = "2.00"
currency = "USD"
fx_rate = "1"
tax_mode = "inclusive"
tax_pct = "150.00"
is_overridden = false
created_at = "2026-10-23T09:00:00Z"
updated_at = "2026-10-23T09:00:00Z"

[state.orders.34]
product = 7
customer_type = "business"
customer_name = "Fjord Ltd"
amount = "5000000000000.00"
order_date = "2026-10-24"
gross_amount = "5000000000000.00"
net_amount = "5000000000000.00"
currency = "USD"
fx_rate = "1"
is_overridden = false
created_at = "2026-10-24T09:00:00Z"
updated_at = "2026-10-24T09:00:00Z"

[host]
has_reviews = [[7, false], [8, false], [12, false]]
now = "2026-10-31T10:00:00Z"
today = "2026-10-31"

[attempt]
actor = "staff"
event = "delete_product"

[attempt.args]
id = 8
```

```toml
name = "delete_product reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
unset = ["after.products.8"]
```

```toml
name = "change_status reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
set = { "attempt" = { actor = "staff", event = "change_status", args = { id = 8, status = "draft" } }, "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "update_product reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
set = { "attempt" = { actor = "staff", event = "update_product", args = { id = 8, patch = { stock = 5 } } }, "after.products.8.stock" = 5, "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "update_terms reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
set = { "attempt" = { actor = "staff", event = "update_terms", args = { id = 8, terms = { price = "40.00" } } }, "after.products.8.price" = "40.00", "after.products.8.sale_price" = "40.00", "after.products.8.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "create_product reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
set = { "attempt" = { actor = "staff", event = "create_product", args = { offer = { supplier_name = "Cobalt Tools", product_name = "Hand Drill", supplier_closed = false }, input = {}, acknowledge_duplicate = false } }, "response.new_id" = 13, "after.products.13" = { name = "Hand Drill", supplier_name = "Cobalt Tools", status = "draft", categories = [], featured = false, tax_mode = "exclusive", created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "create_order reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
set = { "attempt" = { actor = "staff", event = "create_order", args = { product_id = 7, overrides = {}, input = { customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31" } } }, "response.new_id" = 40, "after.orders.40" = { product = 7, customer_type = "business", customer_name = "Echo Ltd", amount = "200.00", order_date = "2026-10-31", gross_amount = "200.00", net_amount = "200.00", currency = "USD", fx_rate = "1", is_overridden = false, created_at = "2026-10-31T10:00:00Z", updated_at = "2026-10-31T10:00:00Z" } }
```

```toml
name = "update_order reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
set = { "attempt" = { actor = "staff", event = "update_order", args = { id = 21, patch = { order_date = "2026-10-25" } } }, "after.orders.21.order_date" = "2026-10-25", "after.orders.21.updated_at" = "2026-10-31T10:00:00Z" }
```

```toml
name = "delete_order reports every invariant line and stored refinement that the state before breaks"
base = "broken"
expect = "admitted"
transition = "mismatch"
transition_sites = [75, 76, 77, 90, 92, 93, 95, 100, 115, 118, 122, 124, 125, 127]
set = { "attempt" = { actor = "staff", event = "delete_order", args = { id = 21 } } }
unset = ["after.orders.21"]
```

## Loaded data

These scenarios check a state that the host loads, such as from a seed file, instead of an attempt. Each runs the model's check of a loaded state on its base's state and host values: every invariant line and every refinement of a stored field holds, or the check reports the line. A broken line without a code is a mismatch, data that the model treats as impossible. A broken line with a code reports it, as the refinements of `amount` and `fx_rate` name `amount_not_positive`, and the invariant line of the largest amount names `amount_too_large`. A mismatch beats a code. `load_sites` lists the lines of `model.vard` that report the outcome.

```toml
name = "The state of the transitions is valid"
base = "shop"
load = "valid"
```

```toml
name = "The broken state is a mismatch at each line without a code that it breaks"
base = "broken"
load = "mismatch"
load_sites = [92, 93, 115, 118, 122, 124, 125]
```

```toml
name = "An amount and an FX rate of zero report their refinements' code"
base = "shop"
load = "amount_not_positive"
load_sites = [90, 95]
set = { "state.orders.22.amount" = "0", "state.orders.22.gross_amount" = "0", "state.orders.22.net_amount" = "0", "state.orders.22.fx_rate" = "0" }
```

```toml
name = "A stored tax of 100 reports its refinement's code"
base = "shop"
load = "tax_out_of_range"
load_sites = [75]
set = { "state.products.8.tax_pct" = "100.00" }
```

```toml
name = "A stored negative price reports its refinement's code"
base = "shop"
load = "price_negative"
load_sites = [76]
set = { "state.products.8.price" = "-0.01" }
```

```toml
name = "A stored discount above 100 reports its refinement's code"
base = "shop"
load = "discount_out_of_range"
load_sites = [77]
set = { "state.products.7.discount_pct" = "100.01" }
```

```toml
name = "A stored negative discount reports its refinement's code"
base = "shop"
load = "discount_out_of_range"
load_sites = [77]
set = { "state.products.7.discount_pct" = "-0.01" }
```

```toml
name = "A stored tax of 100 of an order reports its refinement's code"
base = "shop"
load = "tax_out_of_range"
load_sites = [100]
set = { "state.orders.21.tax_pct" = "100.00", "state.orders.21.gross_amount" = "200.00" }
```

```toml
name = "A stored amount above the largest reports the code of its invariant line"
base = "shop"
load = "amount_too_large"
load_sites = [127]
set = { "state.orders.22.amount" = "5000000000000.00", "state.orders.22.gross_amount" = "5000000000000.00", "state.orders.22.net_amount" = "5000000000000.00" }
```

```toml
name = "An amount of zero that leaves the amounts as they were is a mismatch of the amounts lines, which beats the code"
base = "shop"
load = "mismatch"
load_sites = [124, 125]
set = { "state.orders.22.amount" = "0" }
```
