"""Run with python tests/menu_smoke.py using Django and Playwright."""
from pathlib import Path
import shutil
from django.conf import settings
from django.template import Context, Engine
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
if not settings.configured:
    settings.configure(USE_I18N=False)
source = (ROOT / "templates/base.html").read_text(encoding="utf8")
nav = "<nav " + source.split("<nav ", 1)[1].split("</nav>", 1)[0] + "</nav>"
links = [
    dict(type="section", label="Catalog"),
    dict(type="link", label="Products", href="#products?branch=7", active=True),
    dict(type="section", label="Inventory"),
    dict(type="link", label="Stock overview", href="#stock"),
]
html = Engine().from_string(nav).render(Context({"nav": links}))
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
    page = browser.new_page()
    page.set_content('<aside id="sidebar">' + html + '</aside><button id="sidebarToggle"></button>')
    for asset in ["app", "menu"]:
        page.add_style_tag(path=str(ROOT / f"static/css/{asset}.css"))
        page.add_script_tag(path=str(ROOT / f"static/js/{asset}.js"))
    search = page.get_by_role("searchbox")
    products = page.get_by_text("Products", exact=True)
    stock = page.get_by_text("Stock overview")
    assert products.is_visible() and not stock.is_visible()
    page.get_by_role("button", name="Inventory").click()
    assert stock.is_visible()
    page.keyboard.press("Control+k")
    assert search.evaluate("el => el === document.activeElement")
    search.fill("INVENTORY")
    assert stock.is_visible() and not products.is_visible()
    search.fill("Payroll")
    assert page.get_by_text("No matching menus").is_visible()
    assert page.locator("a:visible").count() == 0
    search.press("Escape")
    assert products.is_visible() and stock.is_visible()
    search.fill("prod")
    search.press("Enter")
    assert page.url.endswith("#products?branch=7")
    page.locator("#sidebarToggle").click()
    page.wait_for_selector("input", state="hidden")
    assert stock.is_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    page.keyboard.press("Control+k")
    assert page.locator("body.sidebar-open").count() == 1
    assert search.is_visible()
    browser.close()
