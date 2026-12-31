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
