# Generated for the regulatory approval and invoice-series permissions.
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_alter_access_options"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="access",
            options={
                "default_permissions": (),
                "managed": False,
                "permissions": [
                    ("view_dashboard", "Can view the dashboard"),
                    ("use_pos", "Can use the POS terminal"),
                    ("apply_discounts", "Can apply discounts at the POS"),
                    ("view_products", "Can view products and categories"),
                    ("manage_products", "Can create and edit products"),
                    ("view_cost_price", "Can see product cost prices"),
                    ("view_inventory", "Can view stock levels and movements"),
                    ("manage_inventory", "Can adjust, transfer and count stock"),
                    ("receive_stock", "Can receive goods against purchase orders"),
                    ("manage_suppliers", "Can manage suppliers"),
                    ("manage_purchases", "Can create and manage purchase orders"),
                    ("approve_purchases", "Can approve purchase orders"),
                    ("manage_customers", "Can manage customers"),
                    ("view_sales", "Can view sales transactions"),
                    ("manage_sales_returns", "Can process sales returns and refunds"),
                    ("manage_expenses", "Can manage expenses"),
                    ("view_reports", "Can view operational reports"),
                    ("view_financial_reports", "Can view financial reports"),
                    ("view_users", "Can view users and login history"),
                    ("manage_users", "Can manage users, roles and permissions"),
                    ("manage_settings", "Can change system settings"),
                    ("view_audit_logs", "Can view audit logs"),
                    ("verify_payment_proofs", "Can view, approve and reject digital payment proofs"),
                    ("manage_regulatory_approvals", "Can create and maintain regulatory approval records"),
                    ("verify_regulatory_approvals", "Can verify or reject regulatory approval evidence"),
                    ("manage_invoice_series", "Can configure, activate, suspend and close invoice series"),
                ],
            },
        ),
    ]
