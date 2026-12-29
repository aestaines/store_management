from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.organization.services import create_position


class OrganizationViewsTests(TestCase):
    def test_business_scope_and_search(self):
        User = get_user_model()
        owner = User.objects.create_user(username="orgowner", email="orgowner@example.com")
        other = User.objects.create_user(username="orgother", email="orgother@example.com")
        a = create_business_entity(owner=owner, code="OA", registered_name="Organization A")
        b = create_business_entity(owner=other, code="OB", registered_name="Organization B")
        create_position(actor=owner, business_entity=a, code="local", title="Local engineer")
        create_position(actor=other, business_entity=b, code="foreign", title="Foreign engineer")
        self.client.force_login(owner)
        response = self.client.get(reverse("organization:overview", args=[a.pk]), {"tab": "positions", "q": "engineer"})
        self.assertContains(response, "Local engineer")
        self.assertNotContains(response, "Foreign engineer")
        self.assertEqual(self.client.get(reverse("organization:overview", args=[b.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("organization:overview", args=[a.pk])).status_code, 405)


    def test_metadata_mutations_are_scoped_and_post_only(self):
        from apps.organization.models import JobPosition
        User = get_user_model()
        owner = User.objects.create_user(username="mutowner", email="mutowner@example.com")
        other = User.objects.create_user(username="mutother", email="mutother@example.com")
        a = create_business_entity(owner=owner, code="MA", registered_name="Mutation A")
        b = create_business_entity(owner=other, code="MB", registered_name="Mutation B")
        self.client.force_login(owner)
        url = reverse("organization:metadata_create", args=[a.pk, "positions"])
        self.assertEqual(self.client.post(url, {"name": "Engineer", "code": "eng"}).status_code, 302)
        item = JobPosition.objects.get(business_entity=a, code="eng")
        self.assertEqual(self.client.post(reverse("organization:metadata_edit", args=[a.pk,"positions",item.pk]), {"name":"Senior Engineer","code":"eng"}).status_code,302)
        item.refresh_from_db()
        self.assertEqual(item.title,"Senior Engineer")
        status = reverse("organization:metadata_status", args=[a.pk,"positions",item.pk])
        self.assertEqual(self.client.get(status).status_code,405)
        self.assertEqual(self.client.post(status,{"status":"inactive"}).status_code,302)
        item.refresh_from_db()
        self.assertFalse(item.is_active)
        self.assertEqual(self.client.post(reverse("organization:metadata_create", args=[b.pk,"positions"]),{"name":"Forbidden","code":"bad"}).status_code,403)


    def test_reporting_view_scopes_actions_to_personnel(self):
        from apps.accounts.staff_onboarding import provision_staff_account
        from apps.organization.models import ReportingRelationship
        User = get_user_model()
        owner = User.objects.create_user(username="reportowner", email="reportowner@example.com")
        entity = create_business_entity(owner=owner, code="RA", registered_name="Reporting A")
        def staff(suffix):
            return provision_staff_account(actor=owner, business_entity=entity, username="report"+suffix,
                email="report"+suffix+"@example.com", role="Cashier", employee_id="EMP-R-"+suffix)
        member, supervisor, other = staff("1"), staff("2"), staff("3")
        self.client.force_login(owner)
        url = reverse("organization:reporting", args=[entity.pk, member.pk])
        self.assertEqual(self.client.post(url, {"action":"add","supervisor":supervisor.pk,"is_primary":"on"}).status_code,302)
        link = ReportingRelationship.objects.get(membership=member)
        self.assertContains(self.client.get(url), "Current")
        other_url = reverse("organization:reporting", args=[entity.pk, other.pk])
        self.assertEqual(self.client.post(other_url, {"action":"end","link_id":link.pk}).status_code,404)
        link.refresh_from_db()
        self.assertIsNone(link.ended_at)
        self.assertEqual(self.client.post(url, {"action":"end","link_id":link.pk}).status_code,302)
        link.refresh_from_db()
        self.assertIsNotNone(link.ended_at)


    def test_organization_pagination_preserves_filters(self):
        User = get_user_model()
        owner = User.objects.create_user(username="pageowner", email="pageowner@example.com")
        entity = create_business_entity(owner=owner, code="PA", registered_name="Pagination A")
        self.client.force_login(owner)
        url = reverse("organization:overview", args=[entity.pk])
        for size in (10,25,50,100):
            response = self.client.get(url, {"tab":"positions","q":"engineer","per_page":size})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.context["per_page"],size)
            self.assertIn("tab=positions",response.context["querystring"])
            self.assertIn("q=engineer",response.context["querystring"])


    def test_supervisor_search_and_appointment_scope(self):
        from apps.accounts.staff_onboarding import provision_staff_account
        from apps.organization.models import PersonnelPositionAssignment
        User = get_user_model()
        owner = User.objects.create_user(username="searchowner", email="searchowner@example.com")
        other = User.objects.create_user(username="searchother", email="searchother@example.com")
        a = create_business_entity(owner=owner, code="SA", registered_name="Search A")
        b = create_business_entity(owner=other, code="SB", registered_name="Search B")
        def staff(actor, entity, suffix):
            return provision_staff_account(actor=actor, business_entity=entity, username="search"+suffix,
                email="search"+suffix+"@example.com", role="Cashier", employee_id="EMP-S-"+suffix)
        member, supervisor, foreign = staff(owner,a,"1"), staff(owner,a,"2"), staff(other,b,"3")
        self.client.force_login(owner)
        url = reverse("organization:supervisor_options", args=[a.pk,member.pk])
        self.assertEqual([x["id"] for x in self.client.get(url).json()["results"]], [supervisor.pk])
        self.assertEqual(self.client.get(url, {"q":"EMP-S-3"}).json()["results"], [])
        self.assertEqual(self.client.get(reverse("organization:supervisor_options", args=[b.pk,foreign.pk])).status_code,403)
        self.assertEqual(self.client.post(url).status_code,405)
        local = create_position(actor=owner,business_entity=a,code="local",title="Local")
        external = create_position(actor=other,business_entity=b,code="external",title="External")
        appointment = reverse("organization:appointment",args=[a.pk,member.pk])
        self.assertEqual(self.client.post(appointment,{"position":external.pk}).status_code,200)
        self.assertFalse(PersonnelPositionAssignment.objects.filter(membership=member).exists())
        self.assertEqual(self.client.post(appointment,{"position":local.pk}).status_code,302)
        self.assertEqual(PersonnelPositionAssignment.objects.get(membership=member).position_id,local.pk)


    def test_business_index_search_and_pagination_are_authorized(self):
        User = get_user_model()
        owner = User.objects.create_user(username="indexowner", email="indexowner@example.com")
        other = User.objects.create_user(username="indexother", email="indexother@example.com")
        for i in range(11):
            create_business_entity(owner=owner, code=f"IX{i:02}", registered_name=f"Index Local {i:02}")
        create_business_entity(owner=other, code="IXF", registered_name="Index Foreign")
        self.client.force_login(owner)
        url = reverse("organization:index")
        response = self.client.get(url, {"q": "index", "per_page": 10})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 11)
        self.assertEqual(len(response.context["page_obj"]), 10)
        self.assertNotContains(response, "Index Foreign")
        self.assertIn("q=index", response.context["querystring"])
        response = self.client.get(url, {"q": "ix10"})
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        self.assertContains(response, "Index Local 10")
        response = self.client.get(url, {"q": "IXF"})
        self.assertEqual(response.context["page_obj"].paginator.count, 0)
        self.assertContains(response, "No matching businesses found.")


    def test_position_personnel_current_and_tenant_scope(self):
        from apps.accounts.staff_onboarding import provision_staff_account
        from apps.organization.services import assign_position
        User = get_user_model()
        owner = User.objects.create_user(username="posowner", email="posowner@example.com")
        other = User.objects.create_user(username="posother", email="posother@example.com")
        a = create_business_entity(owner=owner, code="PPA", registered_name="Position A")
        b = create_business_entity(owner=other, code="PPB", registered_name="Position B")
        position = create_position(actor=owner, business_entity=a, code="eng", title="Engineer")
        foreign = create_position(actor=other, business_entity=b, code="eng", title="Engineer")
        member = provision_staff_account(actor=owner, business_entity=a, username="posmember",
            email="posmember@example.com", role="Cashier", employee_id="PP001")
        assign_position(actor=owner, business_entity=a, membership_id=member.pk, position_id=position.pk)
        self.client.force_login(owner)
        url = reverse("organization:position_personnel", args=[a.pk, position.pk])
        self.assertContains(self.client.get(url), "PP001")
        self.assertEqual(self.client.get(url, {"q": "missing"}).context["page_obj"].paginator.count, 0)
        overview = self.client.get(reverse("organization:overview", args=[a.pk]), {"tab": "positions"})
        self.assertEqual(overview.context["page_obj"][0].personnel_count, 1)
        self.assertContains(overview, 'View personnel for Engineer (1)')
        self.assertContains(overview, '<strong>1</strong>')
        self.assertEqual(self.client.get(reverse("organization:position_personnel", args=[a.pk, foreign.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("organization:position_personnel", args=[b.pk, foreign.pk])).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 405)


    def test_bulk_position_service_preserves_history_and_rejects_stale_batches(self):
        from django.core.exceptions import ValidationError
        from apps.accounts.staff_onboarding import provision_staff_account
        from apps.organization.models import PersonnelPositionAssignment
        from apps.organization.services import bulk_assign_position
        User = get_user_model()
        owner = User.objects.create_user(username="bulkposowner", email="bulkposowner@example.com")
        entity = create_business_entity(owner=owner, code="BPA", registered_name="Bulk Position A")
        first = create_position(actor=owner, business_entity=entity, code="first", title="First")
        second = create_position(actor=owner, business_entity=entity, code="second", title="Second")
        members = [provision_staff_account(actor=owner, business_entity=entity, username=f"bulkpos{i}",
            email=f"bulkpos{i}@example.com", role="Cashier", employee_id=f"BP{i:03}") for i in range(2)]
        args = dict(actor=owner, business_entity=entity)
        expected = {m.pk: None for m in members}
        self.assertEqual(bulk_assign_position(**args, position_id=first.pk, expected_assignments=expected)["assigned"], 2)
        with self.assertRaises(ValidationError):
            bulk_assign_position(**args, position_id=second.pk, expected_assignments=expected, confirm_replacements=True)
        expected = dict(PersonnelPositionAssignment.objects.filter(membership__in=members, ended_at__isnull=True).values_list("membership_id", "pk"))
        self.assertEqual(bulk_assign_position(**args, position_id=first.pk, expected_assignments=expected)["unchanged"], 2)
        with self.assertRaises(ValidationError):
            bulk_assign_position(**args, position_id=second.pk, expected_assignments=expected)
        self.assertEqual(bulk_assign_position(**args, position_id=second.pk, expected_assignments=expected, confirm_replacements=True)["replaced"], 2)
        self.assertEqual(PersonnelPositionAssignment.objects.filter(membership__in=members, ended_at__isnull=False).count(), 2)
        self.assertEqual(PersonnelPositionAssignment.objects.filter(membership__in=members, position=second, ended_at__isnull=True).count(), 2)



class BulkPositionViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from apps.accounts.staff_onboarding import provision_staff_account

        def setup_business(code):
            owner = get_user_model().objects.create_user(username=code, email=f"{code}@example.com")
            entity = create_business_entity(owner=owner, code=code, registered_name=f"Retail {code}")
            args = dict(actor=owner, business_entity=entity)
            position = create_position(**args, code="desk", title="Desk assistant")
            member = provision_staff_account(**args, username=f"staff{code}", role="Cashier",
                                             email=f"staff{code}@example.com", employee_id=f"EMP{code}")
            return owner, member, reverse("organization:bulk_position", args=[entity.pk, position.pk])

        cls.owner, cls.member, cls.url = setup_business("BXA")
        _, cls.foreign, cls.other_url = setup_business("BXB")

    def setUp(self):
        self.client.force_login(self.owner)

    def test_search_and_review_stay_in_business(self):
        query = {"options": "1", "q": "staff empbxa"}
        response = self.client.get(self.url, query)
        self.assertEqual([m["id"] for m in response.json()["results"]], [str(self.member.pk)])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(self.url, {"options": "1", "q": "EMPBXB"}).json()["results"], [])
        self.assertEqual(self.client.get(self.other_url, query).status_code, 403)
        invalid = self.client.post(self.url, {"review": "1", "personnel": [self.foreign.pk]})
        self.assertIn("personnel", invalid.context["form"].errors)
        self.assertNotContains(invalid, "Confirm assignments")

    def test_status_position_and_page_filters(self):
        from apps.accounts.staff_onboarding import provision_staff_account
        from apps.organization.models import JobPosition
        from apps.organization.services import assign_position

        args = dict(actor=self.owner, business_entity=self.member.business_entity)
        target = JobPosition.objects.get(business_entity=self.member.business_entity)
        other = create_position(**args, code="support", title="Support")
        assign_position(**args, membership_id=self.member.pk, position_id=other.pk)
        for i in range(11):
            person = provision_staff_account(**args, username=f"worker{i}", email=f"worker{i}@example.com",
                                            employee_id=f"W{i}", role="Personnel")
        assign_position(**args, membership_id=person.pk, position_id=target.pk)

        def results(**filters):
            return self.client.get(self.url, {"options": "1", **filters}).json()

        self.assertEqual(results(status="active")["count"], 0)
        self.assertEqual(results(assignment="free", status="pending")["count"], 10)
        self.assertEqual(results(assignment="other")["results"][0]["position"], "Support")
        self.assertEqual(results(assignment="same")["results"][0]["id"], str(person.pk))
        page = results(page=2, per_page=10)
        self.assertEqual((page["start"], page["end"], page["count"]), (11, 12, 12))
        self.assertEqual(results(per_page=25)["pages"], 1)
        self.assertEqual(results(per_page=999)["end"], 10)

    def test_review_then_confirm_and_reject_stale_replay(self):
        from apps.organization.models import PersonnelPositionAssignment
        appointments = PersonnelPositionAssignment.objects.filter(membership=self.member)
        review = self.client.post(self.url, {"review": "1", "personnel": [self.member.pk]})
        self.assertContains(review, "New appointment")
        self.assertFalse(appointments.exists())
        payload = {"confirm": "1", "token": review.context["token"]}
        self.assertEqual(self.client.post(self.url, payload).status_code, 302)
        self.assertContains(self.client.post(self.url, payload), "Review expired or appointments changed")
        self.assertEqual(appointments.count(), 1)

    def test_expired_and_invalid_reviews_return_to_picker(self):
        from unittest.mock import patch
        import time
        with patch("django.core.signing.time.time", return_value=time.time() - 901):
            review = self.client.post(self.url, {"review": "1", "personnel": [self.member.pk]})
        for token in (review.context["token"], "invalid"):
            response = self.client.post(self.url, {"confirm": "1", "token": token})
            self.assertContains(response, "Review expired or appointments changed")
            self.assertContains(response, "batchSearch")

    def test_both_posts_require_csrf(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        for stage in ("review", "confirm"):
            self.assertEqual(client.post(self.url, {stage: "1"}).status_code, 403)
