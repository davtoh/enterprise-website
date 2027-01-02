import re
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.template import Context, Template
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import translation

from language_management.services.translator import PlaceholderManager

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


class TestEscapeJsDelegationAndHygiene(TestCase):
    def test_event_detail_uses_delegation_escapejs_and_safe_dom(self):
        src = (
            BASE_DIR
            / "intelligent_tracker_hub"
            / "templates"
            / "intelligent_tracker_hub"
            / "event_detail.html"
        ).read_text(encoding="utf-8")
        script = src.split("<script>", 1)[1].split("</script>", 1)[0]

        self.assertIn("badgeContainer.addEventListener('click'", script)
        self.assertIn("e.target.closest('#archiveVaultBtn')", script)
        self.assertIn("document.createElement", script)
        self.assertIn("createTextNode", script)
        self.assertIn("replaceChildren", script)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("{% trans ", script)
        self.assertGreaterEqual(script.count("|escapejs"), 8)

    def test_audited_templates_apply_escapejs_in_js_and_handlers(self):
        templates = (
            "intelligent_tracker_hub/templates/intelligent_tracker_hub/partials/_tracker_status_scripts.html",
            "crm/templates/crm/pipeline.html",
            "erp/templates/erp/dashboard.html",
            "task_runner/templates/task_runner/task_progress_widget.html",
            "home/templates/home/contact.html",
            "home/templates/home/index.html",
            "crm/templates/crm/analytics.html",
        )
        for rel in templates:
            with self.subTest(template=rel):
                src = (BASE_DIR / rel).read_text(encoding="utf-8")
                self.assertIn("|escapejs", src)
                for block in re.findall(r"<script[^>]*>(.*?)</script>", src, flags=re.DOTALL):
                    for tag in re.findall(r"\{%\s*trans\s+[^%]*%\}", block):
                        match = re.search(r"\bas\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*%\}", tag)
                        self.assertIsNotNone(match, f"Bare trans tag in script: {tag}")
                        self.assertIn(f"{{{{ {match.group(1)}|escapejs }}}}", block)

        telemetry = (
            BASE_DIR
            / "intelligent_tracker_hub"
            / "templates"
            / "intelligent_tracker_hub"
            / "partials"
            / "_telemetry_scripts.html"
        ).read_text(encoding="utf-8")
        self.assertIn("TRACKER_I18N.streamPaused", telemetry)
        self.assertIn("TRACKER_I18N.zoneDefault", telemetry)
        self.assertIn("TRACKER_I18N.tripwireDefault", telemetry)
        self.assertIn("TRACKER_I18N.titleEdgeProxy", telemetry)
        self.assertIn("TRACKER_I18N.titleSyntheticMock", telemetry)
        self.assertIn("TRACKER_I18N.titleHubError", telemetry)
        self.assertIn("c.camera_id|escapejs", telemetry)

    def test_french_and_apostrophe_rendering_escapes_js_strings(self):
        client = Client()
        with translation.override("fr"):
            for route_name in ("home:contact", "home:index"):
                with self.subTest(route=route_name):
                    resp = client.get(reverse(route_name))
                    self.assertEqual(resp.status_code, 200)
                    body = resp.content.decode("utf-8")
                    for match in re.finditer(r"onblur=\"this\.placeholder = '([^']*)'\"", body):
                        self.assertNotIn("'", match.group(1))

        # Force apostrophe-laden French translations in event_detail script block
        src = (
            BASE_DIR
            / "intelligent_tracker_hub"
            / "templates"
            / "intelligent_tracker_hub"
            / "event_detail.html"
        ).read_text(encoding="utf-8")
        snippet = src[src.index("{% if event.video_evidence %}\n{% trans"):src.index("{% endblock %}")]
        fake_ctx = Context({
            "event": {"video_evidence": {"id": 42}},
            "csrf_token": "tok'123",
        })
        with patch("django.utils.translation.gettext", return_value="Erreur d'archivage \"test\""):
            rendered = Template("{% load i18n %}" + snippet).render(fake_ctx)
        self.assertIn("\\u0027", rendered)
        self.assertNotIn("d'archivage", rendered)

    def test_analytics_uses_json_script_and_todo_includes_csrf(self):
        analytics_tpl = (BASE_DIR / "crm" / "templates" / "crm" / "analytics.html").read_text(
            encoding="utf-8"
        )
        analytics_view = (BASE_DIR / "crm" / "views" / "base.py").read_text(encoding="utf-8")
        self.assertIn('analytics_data|json_script:"crm-analytics-data"', analytics_tpl)
        self.assertNotIn("analytics_json", analytics_tpl)
        self.assertNotIn("|safe", analytics_tpl)
        self.assertIn('ctx["analytics_data"] = data', analytics_view)
        self.assertNotIn("analytics_json", analytics_view)

        todo_tpl = (BASE_DIR / "todo" / "templates" / "todo" / "index.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("{% csrf_token %}", todo_tpl)
        self.assertIn("X-CSRFToken", todo_tpl)

    def test_contact_list_and_modules_overview_translate_labels(self):
        contact_list = (BASE_DIR / "crm" / "templates" / "crm" / "contact_list.html").read_text(
            encoding="utf-8"
        )
        for label in ("VIP", "Staff", "Contractor", "Visitor", "Restricted", "Banned"):
            self.assertIn(f'{{% trans "{label}" %}}', contact_list)

        modules = (BASE_DIR / "erp" / "templates" / "erp" / "modules_overview.html").read_text(
            encoding="utf-8"
        )
        for label in ("Product Catalog", "AppPlugin Extension Layer", "Chart of Accounts"):
            self.assertIn(f'{{% trans "{label}" %}}', modules)

    def test_dead_assets_removed_and_nginx_repeats_security_headers(self):
        self.assertFalse((BASE_DIR / "templates" / "partials" / "util.js").exists())
        self.assertFalse(
            (BASE_DIR / "user_management" / "templates" / "user_management" / "upload_image_form.html").exists()
        )

        nginx_conf = (BASE_DIR / "nginx" / "templates" / "default.conf.template").read_text(
            encoding="utf-8"
        )
        for loc_marker in ("location /static/ {", "location /media-files/ {"):
            block = nginx_conf.split(loc_marker, 1)[1].split("}", 1)[0]
            self.assertIn("add_header X-Content-Type-Options nosniff always;", block)
            self.assertIn("add_header X-Frame-Options DENY always;", block)
            self.assertIn('add_header Referrer-Policy "strict-origin-when-cross-origin" always;', block)

    def test_placeholder_manager_restore_handles_literal_backslashes(self):
        safe_text, placeholders = PlaceholderManager.protect("Hello %(name)s")
        # Simulate a placeholder containing regex backreference/escape syntax
        literal_payload = [r"\1 \g<0> \n %(name)s"]
        restored = PlaceholderManager.restore(safe_text, literal_payload)
        self.assertEqual(restored, r"Hello \1 \g<0> \n %(name)s")
        self.assertEqual(placeholders, ["%(name)s"])
