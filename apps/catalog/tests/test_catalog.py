import io
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.accounts import roles
from apps.audit_logs.models import AuditLog
from apps.catalog import ean, importer
from apps.catalog.models import Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion
from apps.catalog.services import (ConversionError, conversion_factor, convert_quantity, find_variant_by_code,
                                   generate_internal_barcode, generate_sku, missing_conversions, to_base_quantity)
from apps.core.factories import make_category, make_product, make_unit
from apps.core.testing import RoleTestCase


class EanTests(SimpleTestCase):
    def test_check_digit_and_validation(self):
        self.assertEqual(ean.check_digit("400638133393"), "1")
        self.assertTrue(ean.is_valid_ean13("4006381333931"))
        self.assertFalse(ean.is_valid_ean13("4006381333932"))
        self.assertFalse(ean.is_valid_ean13("12345"))

    def test_encoding_has_95_modules_and_guard_bars(self):
        bits = ean.encode("4006381333931")
        self.assertEqual(len(bits), 95)
        self.assertTrue(bits.startswith("101") and bits.endswith("101"))
        self.assertEqual(bits[45:50], "01010")

    def test_svg_contains_the_code(self):
        self.assertIn("4006381333931", ean.svg("4006381333931"))
        with self.assertRaises(ValueError):
            ean.svg("4006381333932")


class ConversionTests(TestCase):
    def setUp(self):
        self.kg, self.g, self.mg = make_unit("kg", decimal=True), make_unit("g", decimal=True), make_unit("mg", decimal=True)
        self.case, self.btl, self.pcs = make_unit("case"), make_unit("btl"), make_unit("pcs")
        UnitConversion.objects.create(from_unit=self.kg, to_unit=self.g, factor=1000)
        UnitConversion.objects.create(from_unit=self.g, to_unit=self.mg, factor=1000)

    def test_direct_reverse_and_chained_conversions(self):
        self.assertEqual(convert_quantity(2, self.kg, self.g), 2000)
        self.assertEqual(convert_quantity(500, self.g, self.kg), Decimal("0.5"))
        self.assertEqual(convert_quantity(1, self.kg, self.mg), 1000000)

    def test_unrelated_units_cannot_be_converted(self):
        with self.assertRaises(ConversionError):
            convert_quantity(1, self.kg, self.btl)

    def test_product_specific_conversion_only_applies_to_that_product(self):
        soda, water = make_product("Soda", base="btl"), make_product("Water", base="btl")
        UnitConversion.objects.create(from_unit=self.case, to_unit=self.btl, factor=24, product=soda.product)
        self.assertEqual(to_base_quantity(soda.product, 2, self.case), 48)
        with self.assertRaises(ConversionError):
            to_base_quantity(water.product, 2, self.case)

    def test_product_rule_overrides_a_general_rule(self):
        item = make_product("Odd", base="g")
        UnitConversion.objects.create(from_unit=self.kg, to_unit=self.g, factor=900, product=item.product)
        self.assertEqual(conversion_factor(self.kg, self.g, item.product), 900)
        self.assertEqual(conversion_factor(self.kg, self.g), 1000)

    def test_missing_conversions_are_reported(self):
        v = make_product("Soda", base="btl", purchase_unit=self.case)
        self.assertEqual(missing_conversions(v.product), [self.case])
        UnitConversion.objects.create(from_unit=self.case, to_unit=self.btl, factor=24, product=v.product)
        self.assertEqual(missing_conversions(v.product), [])


class CodeGenerationTests(TestCase):
    def test_generated_skus_and_barcodes_are_unique_and_valid(self):
        cat = make_category("Rice", "RICE")
        first = generate_sku(cat)
        ProductVariant.objects.create(product=make_product().product, name="x", sku=first, selling_price=1)
        self.assertNotEqual(generate_sku(cat), first)
        self.assertTrue(first.startswith("RICE-"))
        code = generate_internal_barcode()
        self.assertTrue(ean.is_valid_ean13(code) and code.startswith("200"))
        v = make_product()
        ProductBarcode.objects.create(variant=v, code=code, is_primary=True)
        self.assertNotEqual(generate_internal_barcode(), code)

    def test_find_variant_by_barcode_or_sku(self):
        v = make_product("Noodles")
        ProductBarcode.objects.create(variant=v, code="4800000000011", is_primary=True)
        self.assertEqual(find_variant_by_code("4800000000011"), v)
        self.assertEqual(find_variant_by_code(v.sku.lower()), v)
        self.assertIsNone(find_variant_by_code("nope"))
        v.product.is_active = False
        v.product.save()
        self.assertIsNone(find_variant_by_code("4800000000011"))


def product_post(category, unit, **overrides):
    data = {"name": "Test Noodles", "description": "", "category": category.pk, "subcategory": "", "brand": "",
            "sku": "", "barcode": "", "base_unit": unit.pk, "purchase_unit": "", "selling_unit": "", "cost_price": "8.50",
            "selling_price": "12.00", "wholesale_price": "0", "tax_type": "vat", "min_stock_level": "0",
            "reorder_level": "5", "is_active": "on"}
    data.update(overrides)
    return data


class ProductViewTests(RoleTestCase):
    def setUp(self):
        self.cat, self.unit = make_category("Food", "FOOD"), make_unit("pcs")

    def test_create_makes_default_variant_sku_and_barcode(self):
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit, generate_barcode="on"))
        product = Product.objects.get(name="Test Noodles")
        self.assertRedirects(resp, reverse("catalog:product_detail", args=[product.pk]))
        variant = product.default_variant
        self.assertTrue(variant.sku.startswith("FOOD-"))
        self.assertEqual(variant.selling_price, Decimal("12.00"))
        self.assertEqual(variant.cost_price, Decimal("8.5000"))
        self.assertTrue(ean.is_valid_ean13(variant.primary_barcode))
        self.assertTrue(AuditLog.objects.filter(module="catalog", action="create").exists())

    def test_product_create_and_edit_save_senior_pwd_and_bnpc_eligibility(self):
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("catalog:product_create"),
            product_post(
                self.cat,
                self.unit,
                is_sc_pwd_20_eligible="on",
                is_bnpc_5_eligible="on",
            ),
        )
        product = Product.objects.get(name="Test Noodles")
        self.assertRedirects(response, reverse("catalog:product_detail", args=[product.pk]))
        self.assertTrue(product.is_sc_pwd_20_eligible)
        self.assertTrue(product.is_bnpc_5_eligible)

        response = self.client.post(
            reverse("catalog:product_edit", args=[product.pk]),
            product_post(
                self.cat,
                self.unit,
                sku=product.default_variant.sku,
                is_sc_pwd_20_eligible="on",
            ),
        )
        self.assertRedirects(response, reverse("catalog:product_detail", args=[product.pk]))
        product.refresh_from_db()
        self.assertTrue(product.is_sc_pwd_20_eligible)
        self.assertFalse(product.is_bnpc_5_eligible)

    def test_product_detail_displays_discount_eligibility_and_tracking(self):
        item = make_product("Eligible product")
        product = item.product
        product.is_sc_pwd_20_eligible = True
        product.is_bnpc_5_eligible = False
        product.track_expiry = True
        product.track_batches = False
        product.save()
        self.client.force_login(self.manager)

        response = self.client.get(reverse("catalog:product_detail", args=[product.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Senior Citizen / PWD 20%")
        self.assertContains(response, "BNPC 5%")
        self.assertContains(response, "Eligible")
        self.assertContains(response, "Not eligible")
        self.assertContains(response, "Expiry tracking")
        self.assertContains(response, "Batch tracking")

    def test_variant_edit_uses_responsive_variant_form(self):
        item = make_product("Variant product")
        variant = item
        self.client.force_login(self.manager)

        response = self.client.get(reverse("catalog:variant_edit", args=[variant.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalog/variant_form.html")
        self.assertContains(response, "Variant information")
        self.assertContains(response, "Pricing &amp; codes")
        self.assertContains(response, "Size &amp; color")
        self.assertContains(response, "Selling &amp; weighing")
        self.assertContains(response, "Media")
        self.assertContains(response, "Availability")
        # Layout must contain every actual field once and all required fields
        # before the optional settings, even in the legacy workspace.
        html = response.content.decode()
        essential, optional = html.split('id="catalog-optional-heading"', 1)
        for field in response.context["form"].visible_fields():
            marker = f'data-catalog-field="{field.name}"'
            self.assertEqual(html.count(marker), 1)
            self.assertIn(marker, essential if field.field.required else optional)

    def test_duplicate_sku_and_barcode_are_rejected(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit, sku="ABC-1", barcode="123456"))
        resp = self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit, name="Other", sku="abc-1", barcode="999"))
        self.assertEqual(resp.status_code, 200)
        resp = self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit, name="Third", sku="ZZZ", barcode="123456"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Product.objects.count(), 1)

    def test_subcategory_must_belong_to_the_category(self):
        other = make_category("Other", "OTH")
        sub = Subcategory.objects.create(category=other, name="Misc")
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit, subcategory=sub.pk))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Product.objects.exists())

    def test_price_change_is_audited(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit, sku="PC-1"))
        product = Product.objects.get()
        self.client.post(reverse("catalog:product_edit", args=[product.pk]), product_post(self.cat, self.unit, sku="PC-1", selling_price="15.00"))
        entry = AuditLog.objects.get(action="price_change")
        self.assertEqual(entry.new_values["selling_price"], "15.00")

    def test_staff_without_cost_permission_cannot_set_or_see_cost(self):
        self.client.force_login(self.inventory)
        page = self.client.get(reverse("catalog:product_create"))
        self.assertNotContains(page, "cost_price")
        self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit, cost_price="1", name="Cheap"))
        self.assertEqual(Product.objects.get(name="Cheap").default_variant.cost_price, 0)

    def test_cashier_can_view_but_not_change_the_catalog(self):
        v = make_product("Visible")
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("catalog:product_list")).status_code, 200)
        self.assertNotContains(self.client.get(reverse("catalog:product_list")), "Cost")
        self.assertEqual(self.client.get(reverse("catalog:product_edit", args=[v.product.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("catalog:product_create"), product_post(self.cat, self.unit)).status_code, 403)

    def test_product_list_shows_bulk_controls_only_to_product_managers(self):
        make_product("Bulk selection UI")
        self.client.force_login(self.manager)
        manager_page = self.client.get(reverse("catalog:product_list"))
        self.assertContains(manager_page, "Archive selected")
        self.assertContains(manager_page, "Restore selected")
        self.assertContains(manager_page, 'id="selectAllProducts"')
        self.assertContains(manager_page, 'form="productBulkForm"')

        self.client.force_login(self.cashier)
        cashier_page = self.client.get(reverse("catalog:product_list"))
        self.assertNotContains(cashier_page, "Archive selected")
        self.assertNotContains(cashier_page, 'id="selectAllProducts"')

    def test_bulk_archive_updates_products_variants_and_audit_logs(self):
        first = make_product("Bulk archive one")
        second = make_product("Bulk archive two")
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("catalog:product_bulk_status"),
            {
                "action": "archive",
                "product_ids": [first.product.pk, second.product.pk],
                "next_url": reverse("catalog:product_list") + "?status=all",
            },
        )

        self.assertRedirects(response, reverse("catalog:product_list") + "?status=all")
        for item in (first, second):
            item.product.refresh_from_db()
            item.refresh_from_db()
            self.assertFalse(item.product.is_active)
            self.assertFalse(item.is_active)
        self.assertEqual(
            AuditLog.objects.filter(module="catalog", action="update",
                                    message__contains="(bulk action)").count(),
            2,
        )

    def test_bulk_restore_updates_products_variants_and_audit_logs(self):
        item = make_product("Bulk restore")
        item.product.is_active = False
        item.product.save(update_fields=["is_active", "updated_at"])
        item.is_active = False
        item.save(update_fields=["is_active", "updated_at"])
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("catalog:product_bulk_status"),
            {"action": "restore", "product_ids": [item.product.pk]},
        )

        self.assertRedirects(response, reverse("catalog:product_list"))
        item.product.refresh_from_db()
        item.refresh_from_db()
        self.assertTrue(item.product.is_active)
        self.assertTrue(item.is_active)
        self.assertTrue(AuditLog.objects.filter(
            module="catalog", action="update", message__contains="restored (bulk action)"
        ).exists())

    def test_bulk_status_requires_manage_permission_and_post(self):
        item = make_product("Protected bulk action")
        url = reverse("catalog:product_bulk_status")

        # A user with permission reaches the method restriction: GET is not allowed.
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(url).status_code, 405)

        # A user without permission is denied before the method restriction.
        self.client.force_login(self.cashier)
        response = self.client.post(
            url,
            {"action": "archive", "product_ids": [item.product.pk]},
        )
        self.assertEqual(response.status_code, 403)

        item.product.refresh_from_db()
        self.assertTrue(item.product.is_active)

    def test_bulk_status_rejects_empty_selection_and_invalid_action(self):
        self.client.force_login(self.manager)
        url = reverse("catalog:product_bulk_status")

        response = self.client.post(url, {"action": "archive"})
        self.assertRedirects(response, reverse("catalog:product_list"))

        response = self.client.post(
            url, {"action": "delete", "product_ids": ["1"]}
        )
        self.assertRedirects(response, reverse("catalog:product_list"))

    def test_product_list_filters_by_minimum_selling_price(self):
        cheap = make_product("Cheap item")
        expensive = make_product("Expensive item")
        cheap.selling_price = Decimal("99.00")
        cheap.save()
        expensive.selling_price = Decimal("100.00")
        expensive.save()

        self.client.force_login(self.manager)
        response = self.client.get(reverse("catalog:product_list"), {"min_price": "100"})

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertIn("Expensive item", names)
        self.assertNotIn("Cheap item", names)

    def test_product_list_filters_by_maximum_selling_price(self):
        affordable = make_product("Affordable item")
        expensive = make_product("Expensive item")
        affordable.selling_price = Decimal("100.00")
        affordable.save()
        expensive.selling_price = Decimal("100.01")
        expensive.save()

        self.client.force_login(self.manager)
        response = self.client.get(reverse("catalog:product_list"), {"max_price": "100"})

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertIn("Affordable item", names)
        self.assertNotIn("Expensive item", names)

    def test_product_list_applies_both_price_bounds_inclusively(self):
        below = make_product("Below range")
        minimum = make_product("At minimum")
        maximum = make_product("At maximum")
        above = make_product("Above range")
        for variant, price in (
            (below, "99.99"),
            (minimum, "100.00"),
            (maximum, "200.00"),
            (above, "200.01"),
        ):
            variant.selling_price = Decimal(price)
            variant.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"min_price": "100", "max_price": "200"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"At minimum", "At maximum"})

    def test_invalid_or_negative_price_bounds_are_ignored(self):
        item = make_product("Visible item")
        self.client.force_login(self.manager)

        for params in (
            {"min_price": "not-a-number"},
            {"max_price": "-1"},
        ):
            with self.subTest(params=params):
                response = self.client.get(reverse("catalog:product_list"), params)
                self.assertEqual(response.status_code, 200)
                names = {product.name for product in response.context["page_obj"].object_list}
                self.assertIn(item.product.name, names)

    def test_product_list_filters_expiry_tracked_products(self):
        tracked = make_product("Expiry tracked")
        untracked = make_product("Not expiry tracked")
        tracked.product.track_expiry = True
        tracked.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"expiry_tracking": "tracked"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Expiry tracked"})
        self.assertNotIn(untracked.product.name, names)

    def test_product_list_filters_products_without_expiry_tracking(self):
        tracked = make_product("Expiry tracked")
        untracked = make_product("Not expiry tracked")
        tracked.product.track_expiry = True
        tracked.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"expiry_tracking": "not_tracked"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Not expiry tracked"})
        self.assertNotIn(tracked.product.name, names)

    def test_invalid_expiry_tracking_filter_does_not_hide_products(self):
        tracked = make_product("Expiry tracked")
        untracked = make_product("Not expiry tracked")
        tracked.product.track_expiry = True
        tracked.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"expiry_tracking": "unknown"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Expiry tracked", "Not expiry tracked"})

    def test_product_list_filters_batch_tracked_products(self):
        tracked = make_product("Batch tracked")
        untracked = make_product("Not batch tracked")
        tracked.product.track_batches = True
        tracked.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"batch_tracking": "tracked"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Batch tracked"})
        self.assertNotIn(untracked.product.name, names)

    def test_product_list_filters_products_without_batch_tracking(self):
        tracked = make_product("Batch tracked")
        untracked = make_product("Not batch tracked")
        tracked.product.track_batches = True
        tracked.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"batch_tracking": "not_tracked"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Not batch tracked"})
        self.assertNotIn(tracked.product.name, names)

    def test_invalid_batch_tracking_filter_does_not_hide_products(self):
        tracked = make_product("Batch tracked")
        untracked = make_product("Not batch tracked")
        tracked.product.track_batches = True
        tracked.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"batch_tracking": "unknown"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Batch tracked", "Not batch tracked"})

    def test_product_list_filters_by_tax_type(self):
        taxable = make_product("VAT taxable")
        exempt = make_product("VAT exempt")
        zero_rated = make_product("Zero rated")
        exempt.product.tax_type = Product.TaxType.EXEMPT
        exempt.product.save()
        zero_rated.product.tax_type = Product.TaxType.ZERO
        zero_rated.product.save()

        self.client.force_login(self.manager)
        for tax_type, expected in (
            (Product.TaxType.VAT, {"VAT taxable"}),
            (Product.TaxType.EXEMPT, {"VAT exempt"}),
            (Product.TaxType.ZERO, {"Zero rated"}),
        ):
            with self.subTest(tax_type=tax_type):
                response = self.client.get(
                    reverse("catalog:product_list"),
                    {"tax_type": tax_type},
                )
                self.assertEqual(response.status_code, 200)
                names = {product.name for product in response.context["page_obj"].object_list}
                self.assertEqual(names, expected)

    def test_invalid_tax_type_filter_does_not_hide_products(self):
        make_product("VAT taxable")
        make_product("VAT exempt").product.__class__.objects.filter(
            name="VAT exempt"
        ).update(tax_type=Product.TaxType.EXEMPT)

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"tax_type": "invalid"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"VAT taxable", "VAT exempt"})

    def test_product_list_displays_tax_type(self):
        taxable = make_product("Tax display")
        exempt = make_product("Exempt display")
        exempt.product.tax_type = Product.TaxType.EXEMPT
        exempt.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(reverse("catalog:product_list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tax type")
        self.assertContains(response, "VAT (taxable)")
        self.assertContains(response, "VAT-exempt")

    def test_product_list_combines_product_setting_filters(self):
        match = make_product("Matching settings")
        no_match = make_product("Different settings")
        match.product.track_expiry = True
        match.product.tax_type = Product.TaxType.EXEMPT
        match.product.is_sc_pwd_20_eligible = True
        match.product.is_bnpc_5_eligible = True
        match.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {
                "expiry_tracking": "tracked",
                "tax_type": Product.TaxType.EXEMPT,
                "sc_pwd_eligible": "yes",
                "bnpc_eligible": "yes",
            },
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Matching settings"})
        self.assertNotIn(no_match.product.name, names)

    def test_product_list_filters_senior_pwd_eligibility(self):
        eligible = make_product("Senior PWD eligible")
        other = make_product("Not eligible")
        eligible.product.is_sc_pwd_20_eligible = True
        eligible.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"sc_pwd_eligible": "yes"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"Senior PWD eligible"})
        self.assertNotIn(other.product.name, names)

    def test_product_list_filters_bnpc_eligibility(self):
        eligible = make_product("BNPC eligible")
        other = make_product("Not BNPC eligible")
        eligible.product.is_bnpc_5_eligible = True
        eligible.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(
            reverse("catalog:product_list"),
            {"bnpc_eligible": "yes"},
        )

        self.assertEqual(response.status_code, 200)
        names = {product.name for product in response.context["page_obj"].object_list}
        self.assertEqual(names, {"BNPC eligible"})
        self.assertNotIn(other.product.name, names)

    def test_product_list_displays_product_settings(self):
        variant = make_product("Settings display")
        variant.product.track_expiry = True
        variant.product.is_sc_pwd_20_eligible = True
        variant.product.is_bnpc_5_eligible = True
        variant.product.save()

        self.client.force_login(self.manager)
        response = self.client.get(reverse("catalog:product_list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Expiry tracking")
        self.assertContains(response, "Senior/PWD 20%")
        self.assertContains(response, "BNPC 5%")
        self.assertContains(response, "On")

    def test_archive_hides_product_from_lookup(self):
        v = make_product("Archive me")
        self.client.force_login(self.manager)
        self.client.post(reverse("catalog:product_toggle", args=[v.product.pk]))
        v.refresh_from_db()
        v.product.refresh_from_db()
        self.assertFalse(v.product.is_active or v.is_active)

    def test_variants_and_extra_barcodes(self):
        v = make_product("Juice")
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("catalog:variant_create", args=[v.product.pk]),
                                {"name": "1L", "sku": "", "barcode": "55501", "selling_price": "60", "wholesale_price": "0", "cost_price": "40", "is_active": "on"})
        self.assertEqual(resp.status_code, 302)
        big = ProductVariant.objects.get(product=v.product, name="1L")
        self.assertEqual(big.primary_barcode, "55501")
        self.client.post(reverse("catalog:barcode_create", args=[big.pk]), {"code": "55502"})
        self.assertEqual(big.barcodes.count(), 2)
        resp = self.client.post(reverse("catalog:barcode_create", args=[v.pk]), {"code": "55502"})
        self.assertEqual(resp.status_code, 200)  # already used
        self.assertEqual(find_variant_by_code("55502"), big)

    def test_label_page_renders_barcode_svg(self):
        v = make_product("Labelled")
        ProductBarcode.objects.create(variant=v, code="4006381333931", is_primary=True)
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse("catalog:variant_label", args=[v.pk])), "<svg")

    def test_master_data_crud_and_protected_delete(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("catalog:category_create"), {"name": "Pets", "code": "pet", "is_active": "on"})
        cat = Category.objects.get(name="Pets")
        self.assertEqual(cat.code, "PET")
        self.client.post(reverse("catalog:subcategory_create"), {"category": cat.pk, "name": "Food", "is_active": "on"})
        self.client.post(reverse("catalog:brand_create"), {"name": "Brandy", "is_active": "on"})
        self.assertTrue(Brand.objects.filter(name="Brandy").exists())
        make_product("Pet item", category=cat)
        self.client.post(reverse("catalog:category_delete", args=[cat.pk]))
        self.assertTrue(Category.objects.filter(pk=cat.pk).exists())  # protected: still has products
        empty = Category.objects.create(name="Empty", code="EMP")
        self.client.post(reverse("catalog:category_delete", args=[empty.pk]))
        self.assertFalse(Category.objects.filter(pk=empty.pk).exists())

    def test_conversion_forms(self):
        self.client.force_login(self.manager)
        case = make_unit("case")
        self.client.post(reverse("catalog:conversion_create"), {"from_unit": case.pk, "to_unit": self.unit.pk, "factor": "24"})
        self.assertEqual(UnitConversion.objects.count(), 1)
        resp = self.client.post(reverse("catalog:conversion_create"), {"from_unit": self.unit.pk, "to_unit": case.pk, "factor": "0.5"})
        self.assertEqual(resp.status_code, 200)  # reverse duplicate rejected
        resp = self.client.post(reverse("catalog:conversion_create"), {"from_unit": case.pk, "to_unit": case.pk, "factor": "1"})
        self.assertEqual(resp.status_code, 200)


class ImportExportTests(RoleTestCase):
    HEADER = ",".join(importer.COLUMNS)

    def setUp(self):
        make_unit("pcs")
        self.cat = make_category("Food", "FOOD")

    def upload(self, text, name="p.csv"):
        return SimpleUploadedFile(name, text.encode("utf-8"))

    def row(self, **kw):
        base = {c: "" for c in importer.COLUMNS}
        base.update(name="Imported Item", category="Food", base_unit="pcs", selling_price="25", cost_price="15", tax_type="vat")
        base.update(kw)
        return ",".join(str(base[c]) for c in importer.COLUMNS)

    def test_import_creates_then_updates_by_sku(self):
        result = importer.import_products(self.upload(f"{self.HEADER}\n{self.row(sku='IMP-1', brand='NewBrand')}\n"))
        self.assertTrue(result.ok and result.created == 1)
        v = ProductVariant.objects.get(sku="IMP-1")
        self.assertEqual(v.product.brand.name, "NewBrand")
        self.assertTrue(v.primary_barcode.startswith("200"))
        result = importer.import_products(self.upload(f"{self.HEADER}\n{self.row(sku='IMP-1', selling_price='30')}\n"))
        self.assertEqual((result.created, result.updated), (0, 1))
        v.refresh_from_db()
        self.assertEqual(v.selling_price, Decimal("30.00"))
        self.assertEqual(Product.objects.count(), 1)

    def test_any_bad_row_rejects_the_whole_file(self):
        text = f"{self.HEADER}\n{self.row(sku='OK-1')}\n{self.row(sku='BAD-1', category='Nope')}\n{self.row(sku='BAD-2', selling_price='abc')}\n"
        result = importer.import_products(self.upload(text))
        self.assertFalse(result.ok)
        self.assertEqual([r for r, _ in result.errors], [3, 4])
        self.assertFalse(Product.objects.exists())

    def test_import_view_and_export_round_trip(self):
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("catalog:product_import"), {"file": self.upload(f"{self.HEADER}\n{self.row(sku='RT-1', barcode='777')}\n")})
        self.assertRedirects(resp, reverse("catalog:product_list"))
        csv_resp = self.client.get(reverse("catalog:product_export"))
        body = csv_resp.content.decode("utf-8-sig")
        self.assertIn("RT-1", body)
        self.assertIn("Imported Item", body)
        xlsx = self.client.get(reverse("catalog:product_export"), {"format": "xlsx"})
        from openpyxl import load_workbook

        sheet = load_workbook(io.BytesIO(xlsx.content)).active
        headers = [cell.value for cell in sheet[1]]
        self.assertEqual(headers[:6], [
            "Image", "SKU", "Product", "Category", "Brand", "Price",
        ])
        self.assertIn("Expiry tracking", headers)
        self.assertIn("Tax type", headers)
        self.assertIn("Senior/PWD 20%", headers)
        self.assertIn("BNPC 5%", headers)
        self.assertIn("Stock", headers)
        self.assertIn("Status", headers)
        self.assertEqual(sheet.cell(row=2, column=2).value, "RT-1")
        self.assertEqual(sheet.cell(row=2, column=3).value, "Imported Item")

    def test_product_exports_respect_active_filters_and_sorting(self):
        match_z = make_product("Export Match Z")
        match_a = make_product("Export Match A")
        excluded = make_product("Unrelated Export Product")

        for item in (match_z, match_a):
            item.product.is_active = False
            item.product.save(update_fields=["is_active", "updated_at"])

        self.client.force_login(self.manager)
        params = {
            "q": "Export Match",
            "status": "archived",
            "sort": "name",
            "direction": "desc",
        }

        csv_response = self.client.get(reverse("catalog:product_export"), params)
        self.assertEqual(csv_response.status_code, 200)
        csv_body = csv_response.content.decode("utf-8-sig")
        self.assertIn("Export Match Z", csv_body)
        self.assertIn("Export Match A", csv_body)
        self.assertNotIn("Unrelated Export Product", csv_body)
        self.assertLess(
            csv_body.index("Export Match Z"),
            csv_body.index("Export Match A"),
        )

        xlsx_response = self.client.get(
            reverse("catalog:product_export"),
            {**params, "format": "xlsx"},
        )
        from openpyxl import load_workbook

        sheet = load_workbook(io.BytesIO(xlsx_response.content)).active
        exported_names = [row[2] for row in sheet.iter_rows(min_row=2, values_only=True)]
        self.assertEqual(exported_names, ["Export Match Z", "Export Match A"])

    def test_selected_product_exports_include_only_checked_products(self):
        selected = make_product("Selected Export Product")
        unselected = make_product("Unselected Export Product")
        self.client.force_login(self.manager)

        params = {
            "selection": "selected",
            "product_ids": [str(selected.product.pk)],
            "format": "csv",
        }
        response = self.client.get(reverse("catalog:product_export"), params)
        self.assertEqual(response.status_code, 200)
        csv_body = response.content.decode("utf-8-sig")
        self.assertIn("Selected Export Product", csv_body)
        self.assertNotIn("Unselected Export Product", csv_body)
        for column in (
            "Image", "SKU", "Product", "Category", "Brand", "Price",
            "Expiry tracking", "Tax type", "Senior/PWD 20%", "BNPC 5%",
            "Stock", "Status",
        ):
            self.assertIn(column, csv_body)

        pdf_response = self.client.get(
            reverse("catalog:product_export_pdf"),
            {"selection": "selected", "product_ids": [str(selected.product.pk)]},
        )
        self.assertEqual(pdf_response.status_code, 200)
        self.assertEqual(pdf_response["Content-Type"], "application/pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))

        empty_response = self.client.get(
            reverse("catalog:product_export"),
            {"selection": "selected"},
        )
        self.assertEqual(empty_response.status_code, 400)

    def test_wrong_file_type_is_refused_and_cashier_cannot_import(self):
        self.client.force_login(self.manager)
        resp = self.client.post(reverse("catalog:product_import"), {"file": SimpleUploadedFile("x.exe", b"MZ")})
        self.assertEqual(resp.status_code, 200)
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("catalog:product_import")).status_code, 403)

    def test_export_neutralises_spreadsheet_formulas(self):
        from apps.core.exporting import export_response

        body = export_response("csv", "x", ["a"], [["=1+1"], ["safe"]]).content.decode("utf-8-sig")
        self.assertIn("'=1+1", body)


class SeederTests(TestCase):
    def test_categories_and_subcategories_are_idempotent(self):
        call_command("seed_categories", verbosity=0)
        call_command("seed_categories", verbosity=0)
        call_command("seed_subcategories", verbosity=0)
        self.assertEqual(Category.objects.count(), 16)
        self.assertEqual(Subcategory.objects.count(), 148)
        self.assertEqual(Subcategory.objects.filter(category__name="Rice & Grains").count(), 9)

    def test_units_brands_and_conversions_are_idempotent(self):
        for _ in range(2):
            call_command("seed_units", verbosity=0)
            call_command("seed_brands", verbosity=0)
        from apps.catalog.models import UnitOfMeasurement

        self.assertEqual(UnitOfMeasurement.objects.count(), 14)
        self.assertEqual(UnitConversion.objects.filter(product__isnull=True).count(), 3)
        self.assertGreater(Brand.objects.count(), 50)

    def test_products_seed_is_idempotent_with_stock_and_barcodes(self):
        call_command("seed_store", verbosity=0)
        call_command("seed_products", verbosity=0)
        first = Product.objects.count()
        variants = ProductVariant.objects.count()
        call_command("seed_products", verbosity=0)
        self.assertGreaterEqual(first, 200)
        self.assertEqual(Product.objects.count(), first)
        self.assertEqual(ProductVariant.objects.count(), variants)
        self.assertEqual(Category.objects.filter(products__isnull=False).distinct().count(), 16)
        self.assertTrue(all(ean.is_valid_ean13(b.code) for b in ProductBarcode.objects.all()))
        from apps.inventory.models import StockLevel, StockMovement

        self.assertGreater(StockLevel.objects.count(), 100)
        movements = StockMovement.objects.count()
        call_command("seed_products", verbosity=0)
        self.assertEqual(StockMovement.objects.count(), movements)
        # perishable items carry batches with expiry dates
        self.assertTrue(Product.objects.filter(track_expiry=True).exists())
        self.assertTrue(StockLevel.objects.filter(batch__expiry_date__isnull=False).exists())

    def test_demo_data_command_runs_twice(self):
        call_command("seed_demo_data", verbosity=0)
        call_command("seed_demo_data", verbosity=0)
        from apps.customers.models import Customer
        from apps.expenses.models import ExpenseCategory

        self.assertEqual(Customer.objects.count(), 5)
        self.assertEqual(ExpenseCategory.objects.count(), 9)
