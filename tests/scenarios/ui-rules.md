# Shop interface: rule scenarios

Status: executable scenarios for the rules of the shop interface descriptions. The rules are WebUI's in [web_ui.vard](../../plugins/webui/src/vard_webui/web_ui.vard), which the plugin `webui` gives, and AdminUI's in [admin_ui.vard](../../examples/shop/admin_ui.vard): a form names no field in both `clear_when_empty` and `skip_when_empty`; no two pages of the model have one path; the model has one frame of an application at most; a form that reviews changes has `values`; and each field it reviews has an editor inside it. Each base below is a model written in Vard, which `vard scenarios` checks as the file `scenario.vard` beside `admin_ui.vard`, so that its imports read the shop files. A scenario replaces text of its base, and expects exactly the findings it lists. The scenarios cover the whole shop interface, which keeps every rule, and each rule kept and broken: through a list of fields, `every field of`, and `TYPE fields of`; with and without `values`; and an editor inside a section, under `when`, through `writes`, in a declared element that the form places, on a page that a link in the form opens, declared or written in the link, and outside the form; pages with different paths, with one path, and with paths that insert different names at one place; and one frame and two.

Run from the repository root:

```sh
uv run vard scenarios --mutate examples/shop/admin_ui.vard tests/scenarios/ui-rules.md
```

`sites` lists the lines of the model that report the findings: line 6 is the form, in the pages base, lines 4, 9, and 14 are the pages, and in the frames base with two frames, lines 4 and 7 are the frames.

## Bases

The shop interface, as [ui.vard](../../examples/shop/ui.vard) writes it.

```vard
# base: ui
describe Screens as ShopScreens from "ui.vard"
```

A form that edits a product and reviews two of its changes. Its editor for `stock` stands inside a section.

```vard
# base: product_form
from "actions.vard" import update_product, ProductPatch
from "model.vard" import Product
describe ProductForms as AdminUI from "admin_ui.vard"

form ProductForm(product: Product):
    input: ProductPatch
    values: product
    section "Stock":
        field stock
    field categories
    field note
    clear_when_empty: [stock, categories]
    skip_when_empty: [note]
    review_changes: [stock, categories]
    sends: update_product(product.id, changed(draft, product))
```

Three pages of the shop interface, with their paths.

```vard
# base: pages
describe Pages as AdminUI from "admin_ui.vard"

page ProductsPage:
    path: "/products"
    title: "Products"
    content: []

page NewProductPage:
    path: "/products/new"
    title: "New product"
    content: []

page ProductPage(id: int):
    path: "/products/{id}"
    title: "Product"
    content: []
```

The frame of the shop's application, around one page.

```vard
# base: frames
describe Frames as AdminUI from "admin_ui.vard"

app ShopApp "Shop":
    home: ProductsPage

page ProductsPage:
    path: "/products"
    title: "Products"
    content: []
```

## Every rule kept

```toml
name = "The shop interface keeps every rule"
base = "ui"
expect = []
```

```toml
name = "The product form keeps every rule"
base = "product_form"
expect = []
```

## A field in both lists

```toml
name = "A field that clear_when_empty and skip_when_empty both name"
base = "product_form"
replace = { "skip_when_empty: [note]" = "skip_when_empty: [note, categories]" }
expect = ["WebUI both_empty_behaviors (Product.categories)"]
sites = [6]
```

```toml
name = "Every field of the input in both lists"
base = "product_form"
replace = { "skip_when_empty: [note]" = "skip_when_empty: every field of ProductPatch" }
expect = [
    "WebUI both_empty_behaviors (Product.categories)",
    "WebUI both_empty_behaviors (Product.stock)",
]
```

```toml
name = "The text fields of the input in both lists"
base = "product_form"
replace = { "clear_when_empty: [stock, categories]" = "clear_when_empty: text fields of ProductPatch" }
expect = ["WebUI both_empty_behaviors (Product.note)"]
```

## A review without values

```toml
name = "A form that reviews changes without values"
base = "product_form"
replace = { "    values: product\n" = "" }
expect = ["AdminUI review_needs_values"]
sites = [6]
```

```toml
name = "A form without values that reviews nothing"
base = "product_form"
replace = { "    values: product\n" = "", "    review_changes: [stock, categories]\n" = "" }
expect = []
```

## Editors of the reviewed fields

```toml
name = "A reviewed field without an editor"
base = "product_form"
replace = { "review_changes: [stock, categories]" = "review_changes: [stock, categories, featured]" }
expect = ["AdminUI review_needs_editor (Product.featured)"]
sites = [6]
```

```toml
name = "The editor inside the section removed"
base = "product_form"
replace = { "        field stock\n" = "        field product.launch_date, read_only\n" }
expect = ["AdminUI review_needs_editor (Product.stock)"]
```

```toml
name = "An editor under when counts"
note = "A rule reads the model as written and evaluates no when."
base = "product_form"
replace = { "    field categories\n" = "    field categories when product.featured\n" }
expect = []
```

```toml
name = "A field that writes the reviewed field is its editor"
base = "product_form"
replace = { "        field stock\n" = "        field product.price:\n            writes: stock\n" }
expect = []
```

```toml
name = "A field that shows the reviewed field but writes another is not its editor"
base = "product_form"
replace = { "        field stock\n" = "        field stock:\n            writes: note\n" }
expect = ["AdminUI review_needs_editor (Product.stock)"]
```

```toml
name = "An editor in a declared element that the form places counts"
note = "The form places the view on a line of its section, so the view's field is inside the form."
base = "product_form"
replace = { "        field stock\n" = "        StockView(product)\n", "    sends: update_product(product.id, changed(draft, product))\n" = "    sends: update_product(product.id, changed(draft, product))\n\nview StockView(product: Product):\n    of: product\n    field stock\n" }
expect = []
```

```toml
name = "An editor on a page that a link in the form opens does not count"
note = "A link's to slot is a reference: the page it names is shown elsewhere."
base = "product_form"
replace = { "        field stock\n" = "        link \"Stock\", to StockPage(product)\n", "    sends: update_product(product.id, changed(draft, product))\n" = "    sends: update_product(product.id, changed(draft, product))\n\npage StockPage(product: Product):\n    path: \"/products/{product}/stock\"\n    title: \"Stock\"\n    view:\n        of: product\n        field stock\n" }
expect = ["AdminUI review_needs_editor (Product.stock)"]
```

```toml
name = "An editor on a page written in a link's to slot does not count"
note = "A page written in a reference slot is shown elsewhere too."
base = "product_form"
replace = { "        field stock\n" = "        link \"Stock\":\n            to:\n                path: \"/products/{product}/stock\"\n                title: \"Stock\"\n                view:\n                    of: product\n                    field stock\n" }
expect = ["AdminUI review_needs_editor (Product.stock)"]
```

```toml
name = "An editor outside the form does not count"
base = "product_form"
replace = { "        field stock\n" = "        field product.launch_date, read_only\n", "    sends: update_product(product.id, changed(draft, product))\n" = "    sends: update_product(product.id, changed(draft, product))\n\nsection Extra(product: Product) \"Extra\":\n    field product.stock\n" }
expect = ["AdminUI review_needs_editor (Product.stock)"]
```

## Two pages with one path

```toml
name = "Pages with different paths"
base = "pages"
expect = []
```

```toml
name = "Two pages with one path"
note = "The rule is the description's own: it ranges over the pages of the whole model and reports at each one."
base = "pages"
replace = { '"/products/new"' = '"/products"' }
expect = ["WebUI duplicate_path", "WebUI duplicate_path"]
sites = [4, 9]
```

```toml
name = "Two paths that insert different names at one place"
note = "A path compares as written, with each insertion emptied."
base = "pages"
replace = { "page NewProductPage:" = "page NewProductPage(productId: int):", '"/products/new"' = '"/products/{productId}"' }
expect = ["WebUI duplicate_path", "WebUI duplicate_path"]
sites = [9, 14]
```

## Frames of an application

```toml
name = "One frame"
base = "frames"
expect = []
```

```toml
name = "Two frames"
note = "The rule is the description's own: it ranges over the frames of the whole model and reports at each one."
base = "frames"
replace = { 'app ShopApp "Shop":' = """app OtherApp "Other":
    home: ProductsPage

app ShopApp "Shop":""" }
expect = ["WebUI duplicate_app", "WebUI duplicate_app"]
sites = [4, 7]
```
