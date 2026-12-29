from pathlib import Path

from django.conf import settings
from django.test import Client, TestCase
from django.urls import reverse

BASE_DIR = Path(settings.BASE_DIR)


class TestMultiThemeInteractiveShim(TestCase):
    def setUp(self):
        self.client = Client()

    def test_tailwind_and_minimal_load_shim_without_bootstrap_js(self):
        for theme in ("tailwind", "minimal"):
            with self.subTest(theme=theme):
                resp = self.client.get(reverse("home:index"), {"theme": theme})
                self.assertEqual(resp.status_code, 200)
                body = resp.content.decode("utf-8")
                self.assertIn("css/theme-interactive.css", body)
                self.assertIn("js/theme-interactive.js", body)
                self.assertNotIn("bootstrap.bundle", body)

    def test_bootstrap5_keeps_native_bundle_and_excludes_shim(self):
        resp = self.client.get(reverse("home:index"), {"theme": "bootstrap5"})
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode("utf-8")
        self.assertIn("bootstrap.bundle", body)
        self.assertNotIn("css/theme-interactive.css", body)
        self.assertNotIn("js/theme-interactive.js", body)

    def test_interactive_css_covers_components_grid_and_avoids_important(self):
        css = (BASE_DIR / "static" / "css" / "theme-interactive.css").read_text(encoding="utf-8")
        self.assertIn("@layer adapter", css)
        self.assertNotIn("!important", css)
        for token in (
            ".modal.show",
            ".modal-dialog",
            ".modal-backdrop",
            ".btn-close",
            ".dropdown-menu.show",
            ".dropdown-menu-end",
            ".collapse:not(.show)",
            ".collapse.show",
            ".alert-dismissible",
            ".col-sm-4",
            ".col-sm-5",
            ".col-sm-7",
            ".col-sm-8",
            ".col-md-3",
            ".col-md-5",
            ".col-md-10",
            ".col-lg-9",
            ".col-lg-10",
        ):
            self.assertIn(token, css)

    def test_interactive_js_supports_bs5_data_attributes_and_events(self):
        js = (BASE_DIR / "static" / "js" / "theme-interactive.js").read_text(encoding="utf-8")
        for token in (
            'data-bs-toggle="modal"',
            'data-bs-dismiss="modal"',
            'data-bs-toggle="dropdown"',
            'data-bs-toggle="collapse"',
            'data-bs-dismiss="alert"',
            "data-bs-backdrop",
            "show.bs.modal",
            "shown.bs.modal",
            "hide.bs.modal",
            "hidden.bs.modal",
            "relatedTarget",
            "aria-expanded",
            "Escape",
        ):
            self.assertIn(token, js)

    def test_tailwind_header_dropdowns_have_aria_expanded_and_mobile_parity(self):
        header_path = BASE_DIR / "templates" / "themes" / "tailwind" / "partials" / "header.html"
        selector_path = BASE_DIR / "templates" / "themes" / "tailwind" / "partials" / "theme_selector.html"
        header = header_path.read_text(encoding="utf-8")
        selector = selector_path.read_text(encoding="utf-8")

        self.assertGreaterEqual(header.count(':aria-expanded="open.toString()"'), 5)
        self.assertIn(':aria-expanded="open.toString()"', selector)
        self.assertIn(':aria-expanded="mobileOpen.toString()"', header)

        mobile_block = header.split("<!-- Mobile dropdown menu -->", 1)[1]
        for label in ("Media Gallery", "Brython WebProgram", "REST API", "Site Admin"):
            self.assertIn(label, mobile_block)
