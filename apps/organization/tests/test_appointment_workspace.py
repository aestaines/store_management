from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.accounts.staff_onboarding import provision_staff_account
from apps.organization.models import (
    JobPosition, OrganizationUnit, OrganizationUnitType, PersonnelPositionAssignment,
)


class AppointmentWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="owner", email="owner@example.test")
        business = create_business_entity(owner=cls.owner, code="HM", registered_name="Harbor Market")
        cls.member = provision_staff_account(
            actor=cls.owner, business_entity=business, username="mia", first_name="Mia",
            last_name="Santos", email="mia@example.test", role="Personnel", employee_id="EMP-100",
        )
        cls.url = reverse("organization:appointment", args=[business.pk, cls.member.pk])
        kind = OrganizationUnitType.objects.create(business_entity=business, name="Department")
        cls.unit = OrganizationUnit.objects.create(business_entity=business, name="Front Office", code="FO", unit_type=kind)
        cls.other = OrganizationUnit.objects.create(business_entity=business, name="Retail", code="RTL", unit_type=kind)
        cls.cashier = JobPosition.objects.create(business_entity=business, title="Cashier", code="CS")
        cls.lead = JobPosition.objects.create(business_entity=business, title="Team Lead", code="TL")
        for i in range(11):
            PersonnelPositionAssignment.objects.create(
                membership=cls.member, position=cls.cashier, unit=cls.unit, ended_at=timezone.now())
        cls.current = PersonnelPositionAssignment.objects.create(
            membership=cls.member, position=cls.lead, unit=cls.other)
        PersonnelPositionAssignment.objects.filter(membership=cls.member).update(created_at=timezone.now())

    def setUp(self):
        self.client.force_login(self.owner)

    def test_history_paging_filters_and_current_form_are_independent(self):
        page = self.client.get(self.url)
        self.assertContains(page, "data-searchable-select", count=2)
        self.assertEqual(page.context["page_obj"][0].pk, self.current.pk)
        ended = self.member.personnelpositionassignment_set.filter(ended_at__isnull=False).order_by("-pk")
        params = {"q": "FO", "status": "ended", "per_page": 10, "page": 2}
        response = self.client.get(self.url, params)
        self.assertEqual(list(response.context["page_obj"]), list(ended[10:]))
        self.assertEqual(response.context["form"]["expected"].value(), self.current.pk)
        self.assertEqual(response.context["form"]["unit"].value(), self.other.pk)
        self.assertContains(response, "q=FO&amp;status=ended&amp;per_page=10&page=1#history")
        response = self.client.get(self.url, {"q": "CS", "status": "current"})
        self.assertContains(response, "No appointments match these filters.")
        self.assertEqual(response.context["current"].pk, self.current.pk)

    def test_filtered_transfer_preserves_history_and_rejects_stale_edit(self):
        data = {"position": self.lead.pk, "unit": "", "expected": self.current.pk}
        self.assertRedirects(self.client.post(self.url + "?status=ended", data), self.url)
        response = self.client.post(self.url, data)
        self.assertContains(response, "Current position has changed")
        self.assertIsNone(response.context["current"].unit_id)
        self.assertEqual(response.context["page_obj"].paginator.count, 13)

    def test_inactive_and_foreign_choices_are_excluded(self):
        business = create_business_entity(owner=self.owner, code="ZZ", registered_name="Other")
        kind = OrganizationUnitType.objects.create(business_entity=business, name="Department")
        unit = OrganizationUnit.objects.create(business_entity=business, name="Private", code="Z", unit_type=kind)
        self.cashier.is_active = False
        self.cashier.save()
        response = self.client.post(self.url, {"position": self.cashier.pk, "unit": unit.pk, "expected": self.current.pk})
        self.assertEqual(set(response.context["form"].errors), {"position", "unit"})
        self.assertNotContains(response, "Private")
        self.current.refresh_from_db()
        self.assertIsNone(self.current.ended_at)
