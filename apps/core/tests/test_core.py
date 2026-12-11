import datetime as dt

from django.test import RequestFactory, SimpleTestCase

from apps.core.navigation import build_navigation
from apps.core.testing import RoleTestCase
from apps.core.utils import day_start, next_day_start, paginate, parse_date, short_user_agent


class UtilsTests(SimpleTestCase):
    def test_parse_date(self):
        self.assertEqual(parse_date("2026-03-09"), dt.date(2026, 3, 9))
        self.assertIsNone(parse_date("not-a-date"))
        self.assertIsNone(parse_date(""))

    def test_day_bounds_cover_one_day(self):
        d = dt.date(2026, 3, 9)
        self.assertEqual(next_day_start(d) - day_start(d), dt.timedelta(days=1))

    def test_short_user_agent(self):
        chrome_win = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
        self.assertEqual(short_user_agent(chrome_win), "Chrome on Windows")
        edge = chrome_win + " Edg/120.0"
        self.assertEqual(short_user_agent(edge), "Edge on Windows")
        self.assertEqual(short_user_agent(""), "Browser on unknown OS")

    def test_paginate_keeps_filters_in_querystring(self):
        request = RequestFactory().get("/x/", {"q": "abc", "page": "2"})
        page_obj, qs = paginate(request, list(range(45)), per_page=20)
        self.assertEqual(page_obj.number, 2)
        self.assertEqual(qs, "q=abc")


class NavigationTests(RoleTestCase):
    def labels(self, user):
        return [i["label"] for i in build_navigation(user, "dashboard:index") if i["type"] == "link"]

    def test_cashier_sees_selling_tools_only(self):
        labels = self.labels(self.cashier)
        for expected in ("Dashboard", "POS Terminal", "Transactions", "Products", "Customers"):
            self.assertIn(expected, labels)
        for hidden in ("Users", "Settings", "Audit logs", "Reports", "Purchase orders", "Stock adjustments", "Expenses", "Suppliers"):
            self.assertNotIn(hidden, labels)

    def test_owner_sees_administration(self):
        labels = self.labels(self.owner)
        for expected in ("Dashboard", "Users", "Roles & permissions", "Login history", "Settings", "Audit logs"):
            self.assertIn(expected, labels)

    def test_manager_sees_users_but_not_settings(self):
        labels = self.labels(self.manager)
        self.assertIn("Users", labels)
        self.assertNotIn("Settings", labels)
        self.assertNotIn("Audit logs", labels)

    def test_active_flag(self):
        nav = build_navigation(self.owner, "accounts:user_edit")
        active = [i["label"] for i in nav if i["type"] == "link" and i["active"]]
        self.assertEqual(active, ["Users"])
