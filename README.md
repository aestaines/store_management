# Store Management System

A Retail POS, Inventory, Purchasing and Reporting system for Philippine stores, built with Django 5.2,
MySQL/MariaDB and Bootstrap 5. It covers the daily flow end to end: buy from suppliers, receive stock,
sell at the POS, handle returns, track expenses and see the numbers.

> **Status:** written and statically checked (imports, URL names, template tags), but not yet run against a live
> MySQL database by its author. Run the test suite first (`python manage.py test`) and report anything that fails.

## Setup

Requirements: Python 3.11+, MySQL 8 or MariaDB 10.5+.

```bash
python -m venv venv
venv\Scripts\activate              # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env             # macOS/Linux: cp .env.example .env
```

1. Put a secret key in `.env` (`DJANGO_SECRET_KEY=`), generated with
   `python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"`.
   Add `DB_PASSWORD=` if your MySQL user has one.
2. Create the database: `CREATE DATABASE store_management CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;`
3. Build the tables and load starter data:

```bash
python manage.py makemigrations accounts stores audit_logs catalog inventory suppliers customers purchases sales expenses
python manage.py migrate
python manage.py seed_roles
python manage.py seed_demo_data      # store, units, 16 categories, brands, 270+ sample products, customers, suppliers
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/ and log in. For an empty system instead of sample data run
`seed_roles`, `seed_store --name "Your Store"`, `seed_units`, `seed_categories`, `seed_expense_categories`.

**Upgrading from the Phase 1 zip:** replace the folder, run the `makemigrations` and `migrate` commands above,
then `python manage.py seed_roles --reset` (adds the new permissions; this restores default role permissions).

Run the tests with `python manage.py test` (the MySQL user must be allowed to create `test_store_management`).
Set `DB_ENGINE=sqlite` in `.env` to try everything without MySQL; the parallel-stock test is skipped on SQLite.

## Seed commands (all safe to run repeatedly)

| Command | Creates |
|---|---|
| `seed_roles` | the 7 roles (`--reset` restores default permissions) |
| `seed_store` | a default store with a sales floor and back room |
| `seed_units` | 14 units (piece, pack, box, case, bottle, can, kg, g, L, mL, m, dozen, bundle, sack) and kg-g, L-mL, dozen-piece conversions |
| `seed_categories`, `seed_subcategories` | the 16 categories and 148 subcategories |
| `seed_brands` | common Philippine grocery brands |
| `seed_products` | 270+ illustrative products with barcodes, prices, batches and opening stock |
| `seed_expense_categories` | rent, electricity, water, internet, salaries, transportation, supplies, maintenance, miscellaneous |
| `seed_demo_data` | all of the above plus demo customers, suppliers and expenses |

Sample prices are made-up examples, not supplier quotations. Sample barcodes use the in-store `200...` range.
Tax types on samples (rice, produce, fresh meat, eggs are VAT-exempt) are illustrative; confirm with your accountant.

## How the main things work

- **Units.** Stock is counted in a product's *base unit*. Each product can be bought in a *purchase unit* and sold in a
  *selling unit*. Units convert only when a rule connects them (general rules such as 1 kg = 1000 g, or rules for one
  product such as 1 case = 24 bottles). Cost prices are per base unit; selling prices are per selling unit.
- **Inventory ledger.** `StockLevel` is only changed through `inventory.services.post_movement()`, which locks the row,
  refuses negative stock (unless the store allows it) and writes a `StockMovement` with the balance after.
  Sales take the earliest-expiring batch first and never sell expired batches.
- **Purchasing.** Draft, pending approval, approved, partially received, fully received or cancelled. Stock rises only
  when goods are received. Supplier balance = goods received - payments - returns. Cost uses a moving average.
- **POS.** Barcode scanners type the code and press Enter; manual entry and name search work too. The server recomputes
  every price, discount, tax and total. Each sale carries a one-time key so a double click or retry never charges twice.
  Carts can be held (stock is reserved) and resumed. Payments can be split across cash, cards, GCash, Maya and bank transfer.
- **Tax.** Per store: VAT rate and whether prices already include VAT (default: 12%, included). Products are VAT, exempt or zero-rated.
- **Returns.** Every return refers to its sale, cannot exceed what was sold (counting earlier returns), refunds what the
  customer actually paid, and puts good items back into the batch they came from. Damaged items are refunded, not restocked.
- **Reports.** Revenue, gross profit and net profit are separate lines; cash collected is never treated as profit.
  Every report exports to CSV and Excel. Dates are filtered in Python, not with `__date`, because MySQL needs time zone tables for that.

## Roles

| Role | Main access |
|---|---|
| Super Administrator | everything |
| Store Owner | everything, including users, roles, settings, audit logs |
| Store Manager | catalog, stock, purchasing and approval, customers, sales and returns, expenses, operational reports |
| Cashier | POS, customers, own sales; no cost prices or financial reports |
| Inventory Staff | products, stock, receiving; cannot see cost prices |
| Purchasing Staff | suppliers, purchase orders, receiving, cost prices |
| Accountant / Finance | sales, expenses, all reports including financial |

Owners can change each role at **Roles & permissions**. Users assigned to a store only see that store's records.

## Layout

```
config/            settings and URLs
apps/core/         shared helpers: tables, forms, exports, navigation, store scoping
apps/accounts/     users, roles, login history, sessions
apps/stores/       stores and warehouses (tax and stock settings)
apps/audit_logs/   append-only audit log
apps/catalog/      categories, subcategories, brands, units, products, variants, barcodes, import/export, seeders
apps/inventory/    stock ledger, adjustments, transfers, counts, expiry
apps/suppliers/  apps/customers/  apps/purchases/  apps/sales/  apps/expenses/  apps/reports/  apps/dashboard/
templates/  static/  media/
```

Business rules live in each app's `services.py`; views stay thin.

## Known limits

- Receipts print through the browser's print dialog (80 mm layout). Direct ESC/POS printer drivers are not included.
- No payment gateway integration: card, GCash and Maya payments are recorded, not processed.
- One currency per store. Reports aggregate in Python, which is fine for a small to medium store; very large histories may need SQL-level aggregation.
- Product variants have their own price, SKU, barcodes and stock, but share the product's units and tax type.
- No REST API: the app is server-rendered with a few JSON endpoints for the POS and search boxes.
- Behind a reverse proxy set `USE_HTTPS=True` and review `client_ip()` in `apps/core/utils.py` before relying on logged IP addresses.
