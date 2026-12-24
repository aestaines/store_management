from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity, transfer_business_ownership
from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
from apps.catalog.models import Product
from apps.catalog.tests.test_catalog import product_post
from apps.core.factories import make_product, make_store
from apps.core.models import BusinessSubscription, SubscriptionPlan
from apps.core.registry import synchronize
from apps.core.testing import RoleTestCase
from apps.stores.selectors import get_active_store


class OwnerWorkspaceCatalogTests(RoleTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        synchronize(dry_run=False)
        cls.plan = SubscriptionPlan.objects.create(code="owner-catalog", version=1)
        cls.plan.modules.set(["aes.retail.catalog"])
        cls.business = cls.create_business(cls.owner, "ONE")
        cls.branch, _ = make_store("ONE", business_entity=cls.business)
        cls.product = make_product("Alpha catalog product", business_entity=cls.business).product
        cls.foreign = cls.create_business(cls.manager, "TWO")
        cls.foreign_branch, _ = make_store("TWO", business_entity=cls.foreign)
        cls.foreign_product = make_product("Foreign catalog product", business_entity=cls.foreign).product

    @classmethod
    def create_business(cls, owner, code):
        business = create_business_entity(owner=owner, code=code, registered_name=code)
        BusinessSubscription.objects.create(business=business, plan=cls.plan, starts_at=timezone.now())
        return business

    def setUp(self):
        self.client.force_login(self.owner)
        self.list_url = reverse("catalog:product_list")
        self.switch_url = reverse("stores:workspace_switch")

    def test_unassigned_owner_can_view_own_catalog_without_changing_pos_duty(self):
        response = self.client.get(self.list_url)
        self.assertContains(response, self.product.name)
        self.assertNotContains(response, self.foreign_product.name)
        self.assertEqual(response.context["workspace_branch"], self.branch)
        self.assertEqual(self.client.get(reverse("catalog:product_detail", args=[self.foreign_product.pk])).status_code, 404)
        self.assertEqual(self.client.post(self.switch_url, {"branch": self.foreign_branch.pk}).status_code, 404)
        self.owner.refresh_from_db()
        self.assertIsNone(self.owner.store_id)
        self.assertIsNone(get_active_store(self.owner))
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.owner).exists())
        self.assertFalse(BusinessEntityStaffMembership.objects.filter(user=self.owner).exists())

    def test_multiple_businesses_require_workspace_selection(self):
        another = self.create_business(self.owner, "THREE")
        other_branch, _ = make_store("THREE", business_entity=another)
        item = make_product("Third business catalog product", business_entity=another).product
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.client.post(self.switch_url, {"branch": other_branch.pk})
        response = self.client.get(self.list_url)
        self.assertContains(response, item.name)
        self.assertNotContains(response, self.product.name)

    def test_owner_can_create_product_in_selected_business_without_assignment(self):
        another = self.create_business(self.owner, "THREE")
        branch, _ = make_store("THREE", business_entity=another)
        self.client.post(self.switch_url, {"branch": branch.pk})
        response = self.client.post(
            reverse("catalog:product_create"),
            product_post(self.product.category, self.product.base_unit, name="New workspace product"),
        )
        product = Product.objects.get(name="New workspace product")
        self.assertRedirects(response, reverse("catalog:product_detail", args=[product.pk]))
        self.assertEqual(product.business_entity_id, another.pk)

    def test_stale_workspace_does_not_fall_back_to_another_duty_business(self):
        another = self.create_business(self.owner, "THREE")
        branch, _ = make_store("THREE", business_entity=another)
        self.owner.store = self.branch
        self.owner.save(update_fields=["store"])
        UserStoreAssignment.objects.create(user=self.owner, store=self.branch)
        self.client.post(self.switch_url, {"branch": branch.pk})
        branch.is_active = False
        branch.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.list_url).status_code, 403)

    def test_plan_and_active_branch_are_required(self):
        self.plan.modules.clear()
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.plan.modules.set(["aes.retail.catalog"])
        self.branch.is_active = False
        self.branch.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.list_url).status_code, 403)

    def test_ownership_transfer_removes_inherited_access(self):
        self.client.post(self.switch_url, {"branch": self.branch.pk})
        self.assertContains(self.client.get(self.list_url), self.product.name)
        transfer_business_ownership(actor=self.owner, business_entity=self.business, new_owner=self.manager)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
