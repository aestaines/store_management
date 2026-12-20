from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_permissions import configured_permissions
from apps.organization.services import save_unit, create_position, assign_position, set_supervisor, create_unit_type, end_assignment, designate_primary, replace_position, assignment_history, set_organization_status


class OrganizationTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.com")
        self.other = U.objects.create_user(username="other", email="other@example.com")
        self.a = create_business_entity(owner=self.owner, code="A", registered_name="A")
        self.b = create_business_entity(owner=self.other, code="B", registered_name="B")
        self.kind = create_unit_type(actor=self.owner, business_entity=self.a, name="Department")
        self.other_kind = create_unit_type(actor=self.other, business_entity=self.b, name="Department")

    def unit(self, **kwargs):
        args = dict(actor=self.owner, business_entity=self.a, code="ops", name="Operations", unit_type_id=self.kind.pk)
        args.update(kwargs)
        return save_unit(**args)

    def test_hierarchy_and_cycle(self):
        root = self.unit()
        child = self.unit(code="team", parent_id=root.pk)
        with self.assertRaises(ValidationError):
            self.unit(unit_id=root.pk, parent_id=child.pk)
        root.refresh_from_db()
        self.assertIsNone(root.parent_id)

    def test_cross_business_parent_and_actor(self):
        foreign = self.unit(actor=self.other, business_entity=self.b, unit_type_id=self.other_kind.pk)
        with self.assertRaises(ValidationError):
            self.unit(parent_id=foreign.pk)
        with self.assertRaises(PermissionDenied):
            self.unit(actor=self.other)

    def test_position_independent_of_permissions(self):
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="staff",
            email="staff@example.com", role="Cashier", employee_id="EMP-001")
        before = configured_permissions(member)
        position = create_position(actor=self.owner, business_entity=self.a, code="clerk", title="Sales Clerk")
        assignment = assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk, position_id=position.pk)
        self.assertEqual(assignment.position, position)
        member.refresh_from_db()
        self.assertEqual(configured_permissions(member), before)
        self.assertEqual(member.role, "Cashier")
        self.assertFalse(member.user.is_active)
        foreign = create_position(actor=self.other, business_entity=self.b, code="clerk", title="Clerk")
        with self.assertRaises(ValidationError):
            assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk, position_id=foreign.pk)


    def test_reporting_relationship_scope_and_cycles(self):
        def staff(entity, owner, suffix):
            return provision_staff_account(actor=owner, business_entity=entity, username="staff"+suffix,
                email="staff"+suffix+"@example.com", role="Cashier", employee_id="EMP-"+suffix)
        first = staff(self.a, self.owner, "1")
        second = staff(self.a, self.owner, "2")
        foreign = staff(self.b, self.other, "3")
        def assign(member, supervisor):
            return set_supervisor(actor=self.owner, business_entity=self.a,
                membership_id=member.pk, supervisor_id=supervisor.pk)
        self.assertEqual(assign(first, second).supervisor, second)
        for member, supervisor in [(second, first), (first, first), (first, foreign)]:
            with self.assertRaises(ValidationError):
                assign(member, supervisor)
        self.assertEqual(first.reporting_relationships.get(ended_at__isnull=True).supervisor_id, second.pk)


    def test_unit_type_scope_and_uniqueness(self):
        with self.assertRaises(ValidationError):
            self.unit(unit_type_id=self.other_kind.pk)
        with self.assertRaises(ValidationError):
            create_unit_type(actor=self.owner, business_entity=self.a, name="Department")
        custom = create_unit_type(actor=self.owner, business_entity=self.a, name="Practice Group")
        self.assertEqual(self.unit(unit_type_id=custom.pk).unit_type, custom)


    def test_one_official_position_and_history(self):
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="multi",
            email="multi@example.com", role="Cashier", employee_id="EMP-MULTI")
        first = create_position(actor=self.owner, business_entity=self.a, code="first", title="First")
        second = create_position(actor=self.owner, business_entity=self.a, code="second", title="Second")
        def assign(position, primary=True):
            return assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk,
                position_id=position.pk, is_primary=primary)
        primary = assign(first)
        for flag in (True, False):
            with self.assertRaises(ValidationError):
                assign(second, flag)
        end_assignment(actor=self.owner, business_entity=self.a, assignment_id=primary.pk, kind="position")
        primary.refresh_from_db()
        self.assertIsNotNone(primary.ended_at)
        self.assertNotEqual(assign(second).pk, primary.pk)

    def test_primary_supervisor_switch_preserves_relationships(self):
        def staff(suffix):
            return provision_staff_account(actor=self.owner, business_entity=self.a, username="switch"+suffix,
                email="switch"+suffix+"@example.com", role="Cashier", employee_id="EMP-SWITCH-"+suffix)
        member, first, second = staff("1"), staff("2"), staff("3")
        a = set_supervisor(actor=self.owner, business_entity=self.a, membership_id=member.pk, supervisor_id=first.pk)
        b = set_supervisor(actor=self.owner, business_entity=self.a, membership_id=member.pk, supervisor_id=second.pk, is_primary=False)
        with self.assertRaises(PermissionDenied):
            designate_primary(actor=self.other, business_entity=self.a, assignment_id=b.pk, kind="reporting")
        designate_primary(actor=self.owner, business_entity=self.a, assignment_id=b.pk, kind="reporting")
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertFalse(a.is_primary)
        self.assertTrue(b.is_primary)
        self.assertIsNone(a.ended_at)
        self.assertIsNone(b.ended_at)


    def test_formal_position_replacement_is_atomic(self):
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="promotion",
            email="promotion@example.com", role="Cashier", employee_id="EMP-PROMOTION")
        first = create_position(actor=self.owner, business_entity=self.a, code="junior", title="Junior")
        second = create_position(actor=self.owner, business_entity=self.a, code="senior", title="Senior")
        foreign = create_position(actor=self.other, business_entity=self.b, code="foreign", title="Foreign")
        original = assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk, position_id=first.pk)
        before = configured_permissions(member)
        def replace(position, expected=original.pk):
            return replace_position(actor=self.owner, business_entity=self.a, membership_id=member.pk,
                expected_assignment_id=expected, position_id=position.pk)
        with self.assertRaises(ValidationError):
            replace(foreign)
        original.refresh_from_db()
        self.assertIsNone(original.ended_at)
        with self.assertRaises(ValidationError):
            replace(first)
        replacement = replace(second)
        original.refresh_from_db()
        self.assertIsNotNone(original.ended_at)
        self.assertEqual(replacement.position, second)
        self.assertIsNone(replacement.ended_at)
        with self.assertRaises(ValidationError):
            replace(first)
        self.assertEqual(configured_permissions(member), before)


    def test_position_history_current_first(self):
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="history",
            email="history@example.com", role="Cashier", employee_id="EMP-HISTORY")
        records = []
        for index in range(3):
            position = create_position(actor=self.owner, business_entity=self.a, code=f"history-{index}", title=f"Position {index}")
            if records:
                record = replace_position(actor=self.owner, business_entity=self.a, membership_id=member.pk,
                    expected_assignment_id=records[-1].pk, position_id=position.pk)
            else:
                record = assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk, position_id=position.pk)
            records.append(record)
        history = assignment_history(actor=self.owner, business_entity=self.a, membership_id=member.pk, kind="position")
        self.assertEqual(list(history.values_list("pk", flat=True)), [record.pk for record in reversed(records)])
        with self.assertRaises(PermissionDenied):
            assignment_history(actor=self.other, business_entity=self.a, membership_id=member.pk, kind="position")
        self.assertFalse(assignment_history(actor=self.other, business_entity=self.b, membership_id=member.pk, kind="position").exists())


    def test_organization_lifecycle_dependencies(self):
        root = self.unit()
        child = self.unit(code="child", parent_id=root.pk)
        position = create_position(actor=self.owner, business_entity=self.a, code="life", title="Lifecycle")
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="life",
            email="life@example.com", role="Cashier", employee_id="EMP-LIFE")
        assignment = assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk,
            position_id=position.pk, unit_id=child.pk)
        from django.urls import reverse
        self.client.force_login(self.owner)
        for tab in ("types", "units", "positions"):
            page = self.client.get(reverse("organization:overview", args=[self.a.pk]), {"tab": tab})
            self.assertContains(page, "disabled aria-label=\"Deactivate unavailable")
            self.assertNotContains(page, "Confirm status change")
        def status(kind, target, active=False, actor=self.owner):
            return set_organization_status(actor=actor, business_entity=self.a, kind=kind,
                object_id=target.pk, is_active=active)
        for kind, target in (("unit", root), ("unit", child), ("position", position), ("unit_type", self.kind)):
            with self.assertRaises(ValidationError):
                status(kind, target)
        with self.assertRaises(PermissionDenied):
            status("position", position, actor=self.other)
        end_assignment(actor=self.owner, business_entity=self.a, assignment_id=assignment.pk, kind="position")
        status("position", position)
        status("unit", child)
        status("unit", root)
        status("unit_type", self.kind)
        with self.assertRaises(ValidationError):
            status("unit", child, True)
        status("unit_type", self.kind, True)
        with self.assertRaises(ValidationError):
            status("unit", child, True)
        status("unit", root, True)
        status("unit", child, True)
        status("position", position, True)
        assignment.refresh_from_db()
        self.assertIsNotNone(assignment.ended_at)
        self.assertEqual(assignment.position_id, position.pk)


    def test_personnel_lifecycle_closes_incoming_and_outgoing_links(self):
        from django.db import transaction
        from apps.organization.services import close_personnel_organization_links
        def staff(suffix):
            return provision_staff_account(actor=self.owner, business_entity=self.a, username="leave"+suffix,
                email="leave"+suffix+"@example.com", role="Cashier", employee_id="EMP-LEAVE-"+suffix)
        departing, supervisor, subordinate = staff("1"), staff("2"), staff("3")
        position = create_position(actor=self.owner, business_entity=self.a, code="leave", title="Leaving")
        appointment = assign_position(actor=self.owner, business_entity=self.a, membership_id=departing.pk, position_id=position.pk)
        outgoing = set_supervisor(actor=self.owner, business_entity=self.a, membership_id=departing.pk, supervisor_id=supervisor.pk)
        incoming = set_supervisor(actor=self.owner, business_entity=self.a, membership_id=subordinate.pk, supervisor_id=departing.pk)
        retained = set_supervisor(actor=self.owner, business_entity=self.a, membership_id=subordinate.pk, supervisor_id=supervisor.pk, is_primary=False)
        with transaction.atomic():
            close_personnel_organization_links(actor=self.owner, membership=departing)
        for link in (appointment, outgoing, incoming):
            link.refresh_from_db()
            self.assertIsNotNone(link.ended_at)
        retained.refresh_from_db()
        self.assertIsNone(retained.ended_at)
        self.assertFalse(retained.is_primary)


    def test_shared_staff_deactivation_ends_appointment(self):
        from apps.accounts.staff_access import deactivate_staff_membership
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="legacyclose",
            email="legacyclose@example.com", role="Cashier", employee_id="EMP-LEGACY-CLOSE")
        # Simulate an active legacy membership without granting operational access.
        member.is_active = True
        member.lifecycle_status = "active"
        member.save(update_fields=["is_active", "lifecycle_status"])
        position = create_position(actor=self.owner, business_entity=self.a, code="legacyclose", title="Legacy")
        appointment = assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk, position_id=position.pk)
        with self.assertRaises(PermissionDenied):
            deactivate_staff_membership(actor=self.other, business_entity=self.a, user=member.user)
        appointment.refresh_from_db()
        self.assertIsNone(appointment.ended_at)
        deactivate_staff_membership(actor=self.owner, business_entity=self.a, user=member.user)
        appointment.refresh_from_db()
        member.refresh_from_db()
        self.assertIsNotNone(appointment.ended_at)
        self.assertEqual(member.lifecycle_status, "inactive")


    def test_database_rejects_duplicate_current_links(self):
        from django.db import IntegrityError, transaction
        from apps.organization.models import PersonnelPositionAssignment, ReportingRelationship
        def staff(suffix):
            return provision_staff_account(actor=self.owner,business_entity=self.a,username="db"+suffix,
                email="db"+suffix+"@example.com",role="Cashier",employee_id="EMP-DB-"+suffix)
        member, first, second = staff("1"), staff("2"), staff("3")
        position = create_position(actor=self.owner,business_entity=self.a,code="db",title="DB")
        appointment = assign_position(actor=self.owner,business_entity=self.a,membership_id=member.pk,position_id=position.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PersonnelPositionAssignment.objects.create(membership=member,position=position)
        end_assignment(actor=self.owner,business_entity=self.a,assignment_id=appointment.pk,kind="position")
        assign_position(actor=self.owner,business_entity=self.a,membership_id=member.pk,position_id=position.pk)
        set_supervisor(actor=self.owner,business_entity=self.a,membership_id=member.pk,supervisor_id=first.pk)
        for supervisor, primary in ((first,False),(second,True)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                ReportingRelationship.objects.create(membership=member,supervisor=supervisor,is_primary=primary)
        set_supervisor(actor=self.owner,business_entity=self.a,membership_id=member.pk,supervisor_id=second.pk,is_primary=False)


    def test_active_unit_requires_active_ancestors(self):
        root = self.unit()
        child = self.unit(code="child", parent_id=root.pk)
        def status(unit, active):
            return set_organization_status(actor=self.owner, business_entity=self.a,
                kind="unit", object_id=unit.pk, is_active=active)
        status(child, False)
        status(root, False)
        with self.assertRaises(ValidationError):
            self.unit(code="new", parent_id=root.pk)
        independent = self.unit(code="independent")
        with self.assertRaises(ValidationError):
            self.unit(code="independent", unit_id=independent.pk, parent_id=root.pk)
        independent.refresh_from_db()
        self.assertIsNone(independent.parent_id)
        with self.assertRaises(ValidationError):
            status(child, True)
        child.refresh_from_db()
        self.assertFalse(child.is_active)
        self.assertEqual(child.parent_id, root.pk)
        # Simulate legacy inconsistent metadata to exercise ancestor validation.
        type(child).objects.filter(pk=child.pk).update(is_active=True)
        with self.assertRaises(ValidationError):
            self.unit(code="grandchild", parent_id=child.pk)
        type(child).objects.filter(pk=child.pk).update(is_active=False)
        status(root, True)
        status(child, True)
        self.assertEqual(self.unit(code="grandchild", parent_id=child.pk).parent_id, child.pk)
