from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_permissions import configured_permissions
from apps.organization.services import save_unit, create_position, assign_position, set_supervisor, create_unit_type, end_assignment, designate_primary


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


    def test_multiple_positions_and_history(self):
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="multi",
            email="multi@example.com", role="Cashier", employee_id="EMP-MULTI")
        first = create_position(actor=self.owner, business_entity=self.a, code="first", title="First")
        second = create_position(actor=self.owner, business_entity=self.a, code="second", title="Second")
        def assign(position, primary=True):
            return assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk,
                position_id=position.pk, is_primary=primary)
        primary = assign(first)
        with self.assertRaises(ValidationError):
            assign(second)
        secondary = assign(second, False)
        with self.assertRaises(ValidationError):
            assign(second, False)
        end_assignment(actor=self.owner, business_entity=self.a, assignment_id=primary.pk, kind="position")
        primary.refresh_from_db()
        self.assertIsNotNone(primary.ended_at)
        self.assertIsNone(secondary.ended_at)
        self.assertNotEqual(assign(first).pk, primary.pk)


    def test_primary_switch_preserves_current_assignments(self):
        member = provision_staff_account(actor=self.owner, business_entity=self.a, username="switch",
            email="switch@example.com", role="Cashier", employee_id="EMP-SWITCH")
        first = create_position(actor=self.owner, business_entity=self.a, code="one", title="One")
        second = create_position(actor=self.owner, business_entity=self.a, code="two", title="Two")
        a = assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk, position_id=first.pk)
        b = assign_position(actor=self.owner, business_entity=self.a, membership_id=member.pk, position_id=second.pk, is_primary=False)
        with self.assertRaises(PermissionDenied):
            designate_primary(actor=self.other, business_entity=self.a, assignment_id=b.pk, kind="position")
        designate_primary(actor=self.owner, business_entity=self.a, assignment_id=b.pk, kind="position")
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertFalse(a.is_primary)
        self.assertTrue(b.is_primary)
        self.assertIsNone(a.ended_at)
        self.assertIsNone(b.ended_at)
