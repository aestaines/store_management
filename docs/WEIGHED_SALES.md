# Selling loose goods at the POS

Run `python manage.py migrate` and refresh each open POS. Existing variants stay in Standard mode.

## Configure the catalog

1. In Units, use a kilogram unit with abbreviation **kg** and decimal quantities enabled. For loose goods, the simplest setup uses kg for base, purchase and selling units. Use a separate product for packs sold by the piece. Avoid changing units on historical stock.
2. In Products, open the product and edit its selling variant under **Variants & barcodes**. Choose **Weight (kg / g)** and enter the selling price per kg. Leave all three scale fields blank for manual weighing.
3. To print or scan labels, set the prefix, five-digit PLU and **Weight in grams**. Use matching settings on the scale and in the catalog. Each prefix and PLU pair identifies one variant within the business. Reserve those codes for scales.
4. Receive the actual bulk stock at the branch. For expiry tracking, enter the lot and expiry on receipt.

| Example | Prefix | PLU | Net weight | Value digits |
| --- | --- | --- | --- | --- |
| Pork liempo | 21 | 00125 | 1.500 kg | 01500 |
| Red onions | 21 | 00126 | 0.325 kg | 00325 |
| Garlic | 21 | 00127 | 0.080 kg | 00080 |

## Sell or test

- Search for the product or scan its regular SKU at the cashier. Select kg or g and enter net weight after subtracting the container. Tap the cart quantity to correct the combined weight. Volume and length modes use the selling unit directly.
- For printed stickers, use **Print scale label** on the variant. Enter the net kg for one package, generate the barcode, then print one label through the browser. Choose suitable media for the 56 mm layout and test a scan before use. Each new weight needs its own label. No direct connection to the scale is required for manual entry.
- A compatible scale can print the sticker itself. The supported EAN-13 layout uses a two-digit prefix (20–29), five PLU digits, five value digits and one check digit. Configure the scanner to transmit all 13 digits including the check digit, then Enter. Other layouts need a matching decoder.
- Scan `2100125015007` with the example pork setup. Expect 1.500 kg and ₱525.00 at ₱350/kg before discounts or extra tax. From 100.000 kg, checkout should leave 98.500 kg. Printing alone does not sell stock.
- Scans of the same item combine. Two equal-weight packages may have the same code. A repeat scan adds the weight again. The code identifies the product and amount only. Existing stock allocation rules select lots. The barcode cannot prove which physical lot was packed.
- Measured products are available at the cashier. The customer kiosk uses whole-item counts and excludes measured variants.

## Price-only scales

Prefer labels encoding grams (1–99,999 g). If the scale encodes retail centavos instead, choose **Retail price in centavos** (up to ₱999.99). Keep prices synchronized and replace old labels when rates change. At lookup, the POS infers grams only when one whole-gram weight rounds to the encoded amount at the current rate. Ambiguous amounts require reweighing. A stale price can still imply a different valid weight. Check the printed weight and use manual entry for price discrepancies. Checkout prices the combined quantity using the POS price and applicable discounts. Rounding can differ from adding individually rounded stickers.

## Dedicated Weighing Station

Use this counter when staff weigh individual packages and the cashier must sell the exact lot. The original variant label generator above is still available for simulating external PLU-based scales.

### Upgrade an existing store

With the business workspace, Products and catalog configuration enabled, run the following on the application server.

```powershell
python manage.py migrate
python manage.py prepare_weighing_station --apply
```

The command registers the station on the existing active Products page and enables its permission definition. It assigns no staff grants. Run it before a general page registry sync on an existing installation. For a fresh installation, prepare Products first.

Give counter staff access to the assigned branch, the Products page, View products and Weighing Station → Print. Refresh the POS in every browser. Cashiers use their existing POS permissions to scan stickers. All stations and tills in the branch must use the same database and default sales location.

### Weigh and sell

1. Open **Products → Weighing Station** (`/catalog/weighing/`). Search by SKU, product, variant or PLU, or filter by category. The station lists active Weight variants with a positive retail rate and an inventory record at the default location. A scale PLU is optional for station stickers.
2. Choose Pork Liempo at ₱350.00/kg and select the actual lot. Lots with earlier expiry appear first. Expired or fully quarantined stock cannot be selected. The displayed on-hand balance is before any partial quarantine or reservations. The server checks availability again.
3. For a 2.350 kg gross reading with a 50 g tray, enter **2.350** and **50**. Expect **2.300 kg** and **₱805.00**. Set tare to zero when the scale already subtracted the tray.
4. Choose **Create label**, then **Print label**. Select a compatible printer in the browser and check the 48 mm printable area, margins and paper feed. Adhesive media requires a compatible printer. The station uses manual readings and browser printing.
5. Use **Next package** for a different pack, even at the same weight. For a damaged sticker, reprint the original from history and discard the old copy. Issued means a label was generated. The browser cannot confirm physical printing.
6. Scan all 13 digits at a POS in that branch. Each station package has a unique lookup number, so the weight cannot be read from the digits alone. Verify the locked weight and use retail pricing. Discounts and tax rules still apply. If the rate, stock or expiry changed, verify the lot and replace incorrect stickers.

## Package lifecycle

Run `python manage.py migrate` before opening the updated application. Refresh all open tills after deployment. For an existing station the permission stays the same. New installations also need the setup command above.

**Before switching over**, reconcile outstanding labels from earlier versions. They are marked Legacy and remain unreserved because the original physical package may no longer exist. Inspect and void old labels before creating replacements. Changes here apply to unique station labels. External PLU barcodes carry no individual package record.

Open Products → Variants & barcodes → Edit variant. Use Weight and choose the weighing method. Both is the default. Prepacked only requires a station barcode for POS sales. Set the timeout for customer orders (default 120 minutes), select a pricing policy and optionally disable reweighing. Fixed pricing uses the retail rate when packed. Current pricing uses the retail rate at checkout and prints an estimate. Ordinary discounts and tax rules still apply.

### Weigh to order

Weigh one pack for the customer. Issuing the code sets aside that exact amount in the selected lot. If the customer walks away, the deadline blocks scanning. The package remains reserved until inspected. Open Package monitoring → Orders to reconcile at the end of the day. Overdue packages appear in pending actions for authorized branch staff. A label deadline does not determine food safety.

### Prepacking

Choose Prepacking, then select the actual product and source lot. Enter the gross kg and tare grams for **one** package. Use a quantity from 1 to 200 only for identical packages. Weigh variable packs individually. Check the required total before creating the run. Optional packaging cost is recorded per package. Profit and loss includes it once at sale or as discarded packaging on return, unpacking, reweighing or write-off. A voided misprint is excluded. The selling price is unchanged.

Print one page per package. Test the printer paper settings with two labels first. Shelf labels have no order timeout. The source expiry applies, or enter an earlier date. Undated goods stay eligible until sold or closed. Reprinting keeps the original number. Remove any damaged copies.

For example, pack 40 × 250 g, 40 × 500 g and 30 × 1 kg from 100 kg of sugar. Physical inventory stays at 100 kg with 60 kg in packages and 40 kg loose. Selling one 500 g pack leaves 99.5 kg physical, 59.5 kg in packages and 40 kg loose. The available loose total also excludes expired lots, quarantines and other reservations.

### Reconciliation

Scan the code under Package monitoring or search by product, SKU or batch. Open the box action and enter a reason. Every closure invalidates the original code.

- Return inspected unsold orders, unpack shelf stock, or void an incorrect label to release its reserved weight. Remove the old sticker first.
- Reweigh to issue a new code from the same lot. It keeps any earlier expiry. A failed replacement leaves the old reservation intact.
- Damaged goods or expired product write-offs require direct inventory adjustment permission and reduce physical stock. Product expiry blocks release into loose inventory. Handle paid returns through Sales returns.
- Stock counts include sealed packages. Reconcile missing goods before posting a correction below the packed balance.
