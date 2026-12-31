# Store Management System

A Retail POS, Inventory, Purchasing and Reporting system for Philippine stores, built with Django 5.2, MySQL/MariaDB and Bootstrap 5.

The system covers the daily retail workflow end to end: purchasing from suppliers, receiving stock, selling through the POS, handling returns, tracking expenses, and generating business reports.


## Project documentation and roadmap

Start with these two living documents:

- [Project Guide](docs/PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md) — product goals, company charter, architecture and business rules.
- [Product Master Roadmap](docs/PRODUCT_MASTER_ROADMAP.md) — current priorities, progress, acceptance gates and future plans.

Supporting references:

- [Store release checks and operator acceptance](docs/store-release.md)
- [Enhancement backlog](ENHANCEMENT_BACKLOG.md) — detailed issue register.
- [Personnel administration](docs/enh-322-administration-refinements.md) — detailed account design and setup.
- [POS workspace and user guide](docs/POS_WORKSPACE_AND_USER_GUIDE.md).
- [POS card terminal integration](docs/POS_CARD_TERMINAL_ECR_INTEGRATION.md).
- [BIR compliance assessment](docs/BIR_POS_INVOICING_COMPLIANCE_ASSESSMENT.md) — not a compliance certification.
- [Seller identity verification](docs/ENH-282_SELLER_IDENTITY_VERIFICATION.md) and [invoice series design](docs/ENH-283_INVOICE_NUMBERING_AND_SERIES_DESIGN.md).
- [QA standard](docs/SOFTWARE_DEVELOPMENT_QA_STANDARD.md), [UI/UX standard](docs/UI_UX_QUALITY_STANDARD.md), [CI policy](docs/ci-testing-policy.md) and [local test watcher](docs/LOCAL_HEADED_TEST_WATCHER.md).
- In-app Help & FAQ.

The roadmap supersedes older sequencing and status descriptions. Keep future progress updates in the roadmap and detailed evidence in the issue register; avoid new standalone roadmap files.

---

# PART 1 — BASE SYSTEM DOCUMENTATION

This section documents the original system architecture, modules, setup instructions, business rules, and existing capabilities.

## 1. Project Status

The system is under active development.

The application uses Django 5.2, MySQL/MariaDB and Bootstrap 5. Features are developed incrementally, with attention to business rules, access permissions, store scoping, audit logging, and automated testing.

Before deploying changes, run the relevant test suite:

```bash
python manage.py check
python manage.py test
```

For individual applications, run targeted tests:

```bash
python manage.py test apps.promotions
python manage.py test apps.inventory
```

## 2. Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, Django 5.2 |
| Database | MySQL 8 / MariaDB 10.5+ |
| Frontend | HTML, CSS, JavaScript |
| UI Framework | Bootstrap 5 |
| Icons | Font Awesome |
| Charts | Chart.js |
| Excel Export | openpyxl |
| PDF Export | ReportLab |
| Development Environment | Python virtual environment |

## 3. Setup

Requirements:

- Python 3.11+
- MySQL 8 or MariaDB 10.5+
- pip

Create and activate a virtual environment:

```bash
python -m venv venv
venv\Scripts\activate
```

For macOS/Linux:

```bash
source venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Create the environment file:

```bash
copy .env.example .env
```

For macOS/Linux:

```bash
cp .env.example .env
```

### Environment configuration

1. Set your Django secret key in `.env` (`DJANGO_SECRET_KEY=`).
2. Configure your database connection.
3. Set `DB_PASSWORD=` if your MySQL user has a password.

Generate a Django secret key:

```bash
python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
```

### Create the database

```sql
CREATE DATABASE store_management
CHARACTER SET utf8mb4
COLLATE utf8mb4_unicode_ci;
```

### Build the database and load starter data

```bash
python manage.py makemigrations accounts stores audit_logs catalog inventory suppliers customers purchases sales expenses
python manage.py migrate
python manage.py seed_roles
python manage.py seed_demo_data
python manage.py createsuperuser
python manage.py runserver
```

Open:

```text
http://127.0.0.1:8000/
```

### Starting with an empty system

Instead of loading demo data, run:

```bash
python manage.py seed_roles
python manage.py seed_store --name "Your Store"
python manage.py seed_units
python manage.py seed_categories
python manage.py seed_expense_categories
```

### Upgrading from the Phase 1 zip

Replace the project folder, then run:

```bash
python manage.py makemigrations accounts stores audit_logs catalog inventory suppliers customers purchases sales expenses
python manage.py migrate
python manage.py seed_roles --reset
```

The `--reset` option restores the default role permissions and adds the newer permissions.

### Running tests

```bash
python manage.py test
```

The MySQL user must be allowed to create the test database `test_store_management`.

To test without MySQL, set the following in `.env`:

```env
DB_ENGINE=sqlite
```

The parallel-stock test is skipped on SQLite.

## 4. Seed Commands

All seed commands are designed to be safe to run repeatedly.

| Command | Creates |
|---|---|
| `seed_roles` | Seven default roles |
| `seed_store` | Default store with sales floor and back room |
| `seed_units` | 14 units and common unit conversions |
| `seed_categories` | 16 product categories |
| `seed_subcategories` | 148 subcategories |
| `seed_brands` | Common Philippine grocery brands |
| `seed_products` | 270+ illustrative products |
| `seed_expense_categories` | Common operating expense categories |
| `seed_demo_data` | Demo store, units, categories, brands, products, customers, suppliers and expenses |

Sample prices are illustrative and are not supplier quotations.

Sample barcodes use the in-store `200...` range.

Tax types on sample products are illustrative. Confirm actual tax classifications with your accountant.

## 5. Main System Modules

| Module | Description |
|---|---|
| Dashboard | Business overview, sales summaries and operational indicators |
| Accounts | User accounts, roles, permissions and authentication |
| Stores | Store and warehouse management |
| Audit Logs | Records important system activities |
| Catalog | Categories, subcategories, brands, units, products and variants |
| Inventory | Stock ledger, movements, adjustments, transfers, counts and expiry |
| Suppliers | Supplier records and supplier management |
| Customers | Customer information and management |
| Purchasing | Purchase orders, receiving and supplier balances |
| Sales | POS, transactions, payments and returns |
| Promotions | Product promotions, discount rules and promotion reporting |
| Expenses | Operating expenses and expense categories |
| Reports | Business, sales and financial reports |

## 6. How the Main Features Work

### Units

Stock is counted in a product's base unit.

Each product can have a purchase unit and a selling unit. Units are converted only when a conversion rule connects them.

Examples:

- 1 kg = 1,000 g
- 1 L = 1,000 mL
- 1 dozen = 12 pieces
- Product-specific conversion rules such as 1 case = 24 bottles

Cost prices are maintained per base unit, while selling prices are based on the selling unit.

### Inventory Ledger

`StockLevel` is updated through:

```python
inventory.services.post_movement()
```

The inventory service:

- Locks the relevant stock row.
- Prevents negative stock unless the store permits it.
- Records a `StockMovement`.
- Stores the resulting stock balance.

Sales consume the earliest-expiring batch first and do not sell expired batches.

### Purchasing

Purchase orders support:

- Draft
- Pending approval
- Approved
- Partially received
- Fully received
- Cancelled

Stock increases only when purchased goods are received.

Supplier balances are calculated using:

- Goods received
- Supplier payments
- Purchase returns

Product cost uses a moving-average approach.

### POS

The POS supports:

- Barcode scanning
- Manual product selection
- Product name search
- Server-side price, discount, tax and total calculations
- One-time transaction keys to prevent duplicate sales
- Held carts and resumed transactions
- Split payments

Supported payment recording methods include:

- Cash
- Card
- GCash
- Maya
- Bank transfer

Payment methods are recorded by the application; external payment processing is not integrated.

### Tax

Tax configuration is maintained per store.

The default VAT rate is 12%, with prices configured as VAT-inclusive.

Products support:

- VAT
- VAT-exempt
- Zero-rated

### Returns

Returns reference the original sale.

The system:

- Prevents returning more than the quantity sold.
- Accounts for previous returns.
- Refunds the amount actually paid by the customer.
- Restocks good items into their original batches.
- Refunds damaged items without restocking them.

### Reports

Financial reporting distinguishes:

- Revenue
- Gross profit
- Net profit
- Cash collected

Cash collected is not treated as profit.

Reports support filtering and data export according to the capabilities of each report.

## 7. Roles and Permissions

| Role | Main access |
|---|---|
| Super Administrator | Platform setup, owner assignment, initial manager setup and exceptional support across businesses |
| Store Owner | Business oversight for the designated owner. The account role alone does not establish ownership. |
| Store Manager | Catalog, inventory, purchasing, approvals, customers, sales, returns, expenses and operational reports |
| Cashier | POS, customers and own sales; no cost prices or financial reports |
| Inventory Staff | Products, stock and receiving; cannot see cost prices |
| Purchasing Staff | Suppliers, purchase orders, receiving and cost prices |
| Accountant / Finance | Sales, expenses and financial reports |

Only active platform superusers can edit global roles under **Roles & Permissions**.

### Who runs the business when the owner is away?

A **Business Administrator** is appointed for a specific business. There is no Business Administrator option in the global role dropdown. Do not grant Super Administrator or Store Owner just to delegate work.

For an eligible active account, open **Business Users → Administrators**, choose the business, select **Add administrator**, then **Confirm appointment**. Use **Manage permissions** to select the permitted duties. Check branch assignments separately for operational work.

For a new login, use **Invite new administrator**. The recipient verifies the invitation with a one-time email code and sets their own password. See [Business administrator setup and eligibility](docs/enh-322-administration-refinements.md#appointing-a-business-administrator-today) for local email testing and permission setup.

## 8. Project Structure

```text
config/
    Settings and URL configuration

apps/
    core/
        Shared helpers, tables, forms, exports,
        navigation and store scoping

    accounts/
        Users, roles, login history and sessions

    stores/
        Stores and warehouses

    audit_logs/
        Append-only audit logs

    catalog/
        Categories, subcategories, brands, units,
        products, variants, barcodes and seeders

    inventory/
        Stock ledger, adjustments, transfers,
        counts and expiry

    suppliers/
        Supplier management

    customers/
        Customer management

    purchases/
        Purchase orders and receiving

    sales/
        POS, transactions, payments and returns

    expenses/
        Expense management

    promotions/
        Promotion management and reporting

    reports/
        Business and financial reports

    dashboard/
        Dashboard views and summaries

templates/
static/
media/
```

Business rules should live in the appropriate application's `services.py` files. Views should remain focused on request handling, permissions, and rendering.

## 9. Known Limitations

- Receipts print through the browser's print dialog using an 80 mm layout. Direct ESC/POS printer drivers are not included.
- No payment gateway integration. Card, GCash and Maya payments are recorded but not processed.
- One currency per store.
- Reports aggregate in Python, which is suitable for small to medium-sized stores. Very large histories may require SQL-level aggregation.
- Product variants have their own price, SKU, barcodes and stock but share the product's units and tax type.
- No general REST API. The application is server-rendered with selected JSON endpoints for POS and search functionality.
- For HTTPS set `USE_HTTPS=True`. If a trusted proxy terminates TLS and replaces X-Forwarded-Proto, set `DJANGO_TRUST_PROXY_SSL_HEADER=True` too. Review `client_ip()` in `apps/core/utils.py` before relying on logged IP addresses.

---

# PART 2 — ADDITIONAL FEATURES AND IMPROVEMENTS

This section documents improvements introduced after the original base documentation.

These enhancements are maintained separately so that the original system architecture and business rules remain clear.

## 1. Promotion Management Enhancements

**Status: Implemented**

### Promotion Status Management

Promotions support the following statuses:

- Active
- Scheduled
- Expired
- Inactive

Status is determined using the promotion's activation setting and configured date range.

### Activation and Deactivation

- Activate and deactivate actions are available from the promotion interface.
- Confirmation is required before changing the status.
- Success and confirmation messages are displayed.
- Status changes are recorded in the audit log.
- Action visibility depends on the user's permissions and the current promotion state.

### Promotion Validation and Warnings

- Prevents overlapping promotions for the same product and store within conflicting date ranges.
- Displays warnings for products already covered by other promotions.
- Provides expiration-related warnings.
- Supports promotion visibility according to store assignment.

### Promotion Detail and Permissions

- Promotion details display relevant promotion information.
- View, edit, delete, activate and deactivate actions respect permissions.
- Store-scoped users are restricted to manageable promotions within their assigned store.

## 2. Promotion Reporting Enhancements

**Status: Implemented; final PDF layout and UI verification pending**

A dedicated Promotion Report provides visibility into the performance of promotions.

### Report Metrics

| Metric | Description |
|---|---|
| Transactions | Number of distinct transactions involving the promotion |
| Products Sold | Number of distinct products sold using the promotion |
| Quantity Sold | Total quantity sold |
| Returned Quantity | Total returned quantity |
| Discounts Granted | Total promotion discounts |
| Sales Generated | Net sales after refunds |

### Report Filters

- Date range
- Store
- Promotion status
- Keyword search

### Pagination

Promotion reports use the shared pagination system:

- 10 records per page
- 25 records per page
- 50 records per page
- 100 records per page
- Previous and Next navigation
- Query parameter preservation

### Export Capabilities

| Export | Status |
|---|---|
| CSV | Implemented and verified |
| Excel | Implemented and verified |
| PDF | Implemented; visual layout verification pending |

Exports preserve the selected report filters and export all matching records rather than only the current page.

Export actions are organized under a single dropdown button.

## 3. Dashboard Enhancements

**Status: Implemented in code; final UI verification pending**

A Promotions summary card has been added to the dashboard.

The card displays:

- Total promotions
- Active promotions
- Link to Promotion Management

The card uses permission-based visibility and follows the store visibility rules used by the Promotions module.

## 4. Inventory Hierarchy Improvements

**Status: Partially implemented**

Store and warehouse filtering has been improved in selected inventory pages.

| Inventory Feature | Enhancement Status |
|---|---|
| Stock Overview | Store and warehouse filtering implemented |
| Stock Movements | Store and warehouse filtering implemented |
| Stock Transfers | Source and destination hierarchy filters planned |
| Physical Stock Counts | Store and warehouse filters planned |
| Expiry Monitoring | Store and warehouse filters planned |
| Inventory Valuation | Store and warehouse filters planned |
| Stock Adjustments | Store and warehouse filters planned |

The objective is to make inventory visibility consistent across stores, warehouses and related workflows.

## 5. Shared UI and Pagination Improvements

**Status: Implemented**

### Pagination

A reusable pagination system is available for list pages.

Features include:

- Configurable page size.
- Supported page sizes of 10, 25, 50 and 100.
- Previous and Next navigation.
- Preservation of existing search and filter parameters.
- Consistent pagination behavior across supported list pages.

### Navigation

- Sidebar scroll position is retained when navigating between pages.
- Improved toolbar organization.
- Reusable toolbar and list-page components.

## 6. Additional Planned Enhancements

The following improvements remain part of the development roadmap.

### Inventory Monitoring

- Dedicated Inventory Monitoring page.
- Low-stock and out-of-stock monitoring.
- Available stock balance visibility.
- Stock movement history and audit trail.
- Improved stock hierarchy filtering.

### Batch Expiry Monitoring

- Dedicated Batch Expiry Monitoring page.
- Expired stock identification.
- Upcoming expiry alerts.
- Expiry-based stock monitoring and reporting.

### Stock Transfers

- Source store and warehouse filters.
- Destination store and warehouse filters.
- Improved source and destination tracking.
- Transfer history and audit trail.

### Inventory Reports and Exports

Planned exports include:

- Products
- Categories and subcategories
- Inventory overview
- Stock monitoring
- Expiry monitoring
- Stock movements
- Stock transfers
- Inventory valuation

Supported formats targeted:

- CSV
- Excel
- PDF

Exports should respect the user's permissions, store scope and active report filters.

### Promotion Enhancements

Further planned improvements:

- Duplicate existing promotions.
- Extend promotion dates.
- Additional promotion bulk actions.
- More detailed promotion performance reporting.

---

# PART 3 — DEVELOPMENT AND MAINTENANCE GUIDELINES

## 1. Development Approach

New features should be implemented incrementally.

Recommended workflow:

1. Inspect the existing implementation.
2. Identify the smallest required change.
3. Preserve existing business rules and permissions.
4. Implement the change.
5. Run Django system checks.
6. Run relevant application tests.
7. Verify the user interface.
8. Update this documentation.

## 2. Testing Guidelines

Run the Django system check:

```bash
python manage.py check
```

Run the full test suite:

```bash
python manage.py test
```

Run application-specific tests when developing a module:

```bash
python manage.py test apps.promotions
python manage.py test apps.inventory
python manage.py test apps.sales
```

Record test results accurately. Passing tests for one application do not automatically mean that the entire system test suite passes.

## 3. Scheduled Maintenance Commands

Some operational workflows are exposed as Django management commands and must be invoked by the deployment environment. Django does not run these commands automatically.

### Expired regulatory approvals

Run the following command once daily:

```bash
python manage.py process_expired_regulatory_approvals
```

The command deactivates expired regulatory approvals while retaining their Verified status, suspends linked invoice series that are still Active, and writes audit records. It is safe to run repeatedly; already-processed records are not changed again.

**Windows deployment:** Configure Windows Task Scheduler to run daily at a consistent time (for example, shortly after midnight in the server's configured local timezone). Set the action's program to the Python executable inside the project's virtual environment, its arguments to:

```text
manage.py process_expired_regulatory_approvals
```

Set **Start in** to the project root directory (the directory containing `manage.py`). Use the same environment variables and production settings as the web application.

**Linux deployment:** Add a cron entry using the absolute path to the project's virtual-environment Python executable and the absolute path to `manage.py`. For example:

```cron
10 0 * * * /path/to/project/.venv/bin/python /path/to/project/manage.py process_expired_regulatory_approvals
```

Configure the scheduler's timezone deliberately and ensure it matches the timezone used by Django's `TIME_ZONE` setting. Monitor task history or command output so failures are noticed. Until the scheduler is configured and verified in a deployment environment, the command must be run manually.

## 4. Documentation Maintenance

Keep the documentation divided into three areas:

- **POS design and cashier guide:** [POS Workspace Design and User Guide](docs/POS_WORKSPACE_AND_USER_GUIDE.md). This is the reference for the agreed terminal-entry flow, desktop/mobile workspace, barcode and product search behavior, compact split-payment proof controls, and future cashier instructions. Planned items are clearly distinguished from shipped functionality.

- **Part 1 — Base System Documentation:** Core architecture, setup, modules and business rules.
- **Part 2 — Additional Features and Improvements:** New features, enhancements, implementation status and planned work.
- **Part 3 — Development and Maintenance Guidelines:** Development workflow, testing, scheduled maintenance commands and documentation practices.

When a planned feature is implemented, update its status and record the relevant test or UI verification result.

---

**End of Documentation**