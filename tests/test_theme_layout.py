"""Layout and header parity contract tests across Bootstrap 5 and Tailwind themes."""

from html.parser import HTMLParser
from pathlib import Path

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import translation

from menu_management.models import Menu, MenuItem
from theme_management.middleware import clear_current_theme


REPO_ROOT = Path(__file__).resolve().parent.parent


class _HeaderDOMInspector(HTMLParser):
    """Collect `<header>` nesting depth and key elements inside the header landmark."""

    def __init__(self) -> None:
        super().__init__()
        self.header_depth = 0
        self.max_header_depth = 0
        self.header_attrs: list[dict[str, str]] = []
        self.elements: list[tuple[str, dict[str, str]]] = []
        self.mobile_drawer_depth = 0
        self.mobile_drawer_chunks: list[str] = []

    def _class_set(self, attrs_dict: dict[str, str]) -> set[str]:
        return set(attrs_dict.get("class", "").split())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {k: (v or "") for k, v in attrs}
        if tag == "header":
            self.header_depth += 1
            self.max_header_depth = max(self.max_header_depth, self.header_depth)
            self.header_attrs.append(attrs_dict)
        if self.header_depth > 0:
            self.elements.append((tag, attrs_dict))
            classes = self._class_set(attrs_dict)
            if self.mobile_drawer_depth > 0:
                self.mobile_drawer_depth += 1
                self.mobile_drawer_chunks.append(
                    f"<{tag} {' '.join(f'{k}={v}' for k, v in attrs_dict.items())}>"
                )
            elif tag == "div" and "x-show" in attrs_dict and (
                "xl:hidden" in classes or "lg:hidden" in classes or "mobile-nav-drawer" in classes
            ):
                self.mobile_drawer_depth = 1
                self.mobile_drawer_chunks.append(attrs_dict.get("class", ""))

    def handle_endtag(self, tag: str) -> None:
        if self.mobile_drawer_depth > 0:
            self.mobile_drawer_depth -= 1
        if tag == "header" and self.header_depth > 0:
            self.header_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.mobile_drawer_depth > 0 and data.strip():
            self.mobile_drawer_chunks.append(data.strip())


def _inspect_header(html: str) -> _HeaderDOMInspector:
    parser = _HeaderDOMInspector()
    parser.feed(html)
    return parser


def _seed_sample_main_menu() -> None:
    menu, _ = Menu.objects.update_or_create(
        slug="main_navbar",
        defaults={"title": "Main Navbar", "is_active": True},
    )
    menu.items.all().delete()
    MenuItem.objects.create(
        menu=menu,
        title="Page d'accueil principale",
        url_name="home:index",
        order=10,
        is_visible=True,
    )
    parent = MenuItem.objects.create(
        menu=menu,
        title="Applications Entreprise",
        url_name="home:services",
        order=20,
        is_visible=True,
    )
    MenuItem.objects.create(
        menu=menu,
        parent=parent,
        title="Gestion des Contacts",
        url_path="/contact/",
        order=1,
        is_visible=True,
    )
    cache.clear()


@pytest.fixture(autouse=True)
def _isolate_theme_and_menu_cache():
    cache.clear()
    clear_current_theme()
    yield
    cache.clear()
    clear_current_theme()


@pytest.mark.django_db
class TestBootstrap5HeaderParity:
    """Verify Bootstrap 5 header alignment, sticky layering, and wrapping parity."""

    def test_theme_tokens_header_layer_override_and_zero_important(self):
        css = (REPO_ROOT / "static/css/theme-tokens.css").read_text(encoding="utf-8")
        assert "@layer components" in css
        assert "#header.site-header" in css
        assert "#header:has(> .tw-header-bar)" in css
        assert "position: sticky;" in css
        assert "padding: 0;" in css
        assert ".header-scrolled" in css
        assert "white-space: nowrap;" in css
        assert '[aria-current="page"]' in css
        assert "!important" not in css

    @pytest.mark.parametrize("lang", ["en", "fr"])
    @pytest.mark.parametrize("route_name", ["home:index", "home:contact"])
    def test_bs5_header_alignment_and_nowrap_en_and_fr(self, client, lang, route_name):
        with translation.override(lang):
            response = client.get(f"{reverse(route_name)}?theme=bootstrap5")
        assert response.status_code == 200
        dom = _inspect_header(response.content.decode("utf-8"))

        assert dom.max_header_depth == 1
        outer_classes = set(dom.header_attrs[0].get("class", "").split())
        assert dom.header_attrs[0].get("id") == "header"
        assert {"site-header", "sticky-top"}.issubset(outer_classes)

        navs = [a for t, a in dom.elements if t == "nav"]
        assert len(navs) == 1
        assert "sticky-top" not in navs[0].get("class", "").split()

        uls = [a for t, a in dom.elements if t == "ul" and "navbar-nav" in a.get("class", "").split()]
        assert len(uls) >= 2
        assert "align-items-lg-center" in uls[0].get("class", "").split()
        assert "flex-shrink-0" in uls[1].get("class", "").split()

        nav_links = [
            a for t, a in dom.elements
            if t in ("a", "button") and "nav-link" in a.get("class", "").split()
        ]
        assert nav_links
        assert all("text-nowrap" in a.get("class", "").split() for a in nav_links)

        active_links = [a for a in nav_links if a.get("aria-current") == "page"]
        assert len(active_links) == 1
        assert "text-primary" not in active_links[0].get("class", "").split()

    def test_bs5_header_dynamic_menu_with_children_aligned(self, client):
        _seed_sample_main_menu()
        response = client.get(f"{reverse('home:index')}?theme=bootstrap5")
        assert response.status_code == 200
        dom = _inspect_header(response.content.decode("utf-8"))

        uls = [a for t, a in dom.elements if t == "ul" and "navbar-nav" in a.get("class", "").split()]
        assert "align-items-lg-center" in uls[0].get("class", "").split()
        nav_links = [
            a for t, a in dom.elements
            if t in ("a", "button") and "nav-link" in a.get("class", "").split()
        ]
        assert all("text-nowrap" in a.get("class", "").split() for a in nav_links)
        assert any("dropdown-toggle-split" in a.get("class", "").split() for a in nav_links)


@pytest.mark.django_db
class TestTailwindHeaderParity:
    """Verify Tailwind header landmark hygiene, lg breakpoint, wrapping, and mobile drawer."""

    @pytest.mark.parametrize("route_name", ["home:index", "home:contact"])
    def test_tailwind_header_no_nested_header_and_min_height(self, client, route_name):
        response = client.get(f"{reverse(route_name)}?theme=tailwind")
        assert response.status_code == 200
        dom = _inspect_header(response.content.decode("utf-8"))

        assert dom.max_header_depth == 1
        assert dom.header_attrs[0].get("id") == "header"
        divs = [a for t, a in dom.elements if t == "div"]
        assert any("tw-header-bar" in a.get("class", "").split() for a in divs)

        flex_rows = [
            a for a in divs
            if "flex" in a.get("class", "").split() and "justify-between" in a.get("class", "").split()
        ]
        assert len(flex_rows) == 1
        row_classes = set(flex_rows[0].get("class", "").split())
        assert "min-h-16" in row_classes
        assert "h-16" not in row_classes
        assert "gap-2" in row_classes
        assert "2xl:gap-4" in row_classes

    @pytest.mark.parametrize("lang", ["en", "fr"])
    @pytest.mark.parametrize("route_name", ["home:index", "home:contact"])
    def test_tailwind_header_lg_breakpoint_nowrap_and_flex_shrink_en_and_fr(
        self, client, lang, route_name
    ):
        with translation.override(lang):
            response = client.get(f"{reverse(route_name)}?theme=tailwind")
        assert response.status_code == 200
        dom = _inspect_header(response.content.decode("utf-8"))

        desktop_navs = [a for t, a in dom.elements if t == "nav"]
        assert len(desktop_navs) == 1
        nav_classes = set(desktop_navs[0].get("class", "").split())
        assert {"xl:flex", "min-w-0"}.issubset(nav_classes)
        assert "md:flex" not in nav_classes

        right_controls = [
            a for t, a in dom.elements
            if t == "div" and {"hidden", "xl:flex", "flex-shrink-0"}.issubset(a.get("class", "").split())
        ]
        assert right_controls

        theme_buttons = [
            a for t, a in dom.elements
            if t == "button" and a.get("title")
            and "border-gray-300" in a.get("class", "").split()
            and "px-3" in a.get("class", "").split()
        ]
        assert theme_buttons
        assert all("whitespace-nowrap" in a.get("class", "").split() for a in theme_buttons)

        active_links = [
            a for t, a in dom.elements
            if t == "a" and a.get("aria-current") == "page"
        ]
        assert active_links
        assert all("whitespace-nowrap" in a.get("class", "").split() for a in active_links)

        assert not any("md:hidden" in a.get("class", "").split() for _, a in dom.elements)
        assert any("xl:hidden" in a.get("class", "").split() for _, a in dom.elements)

    def test_tailwind_mobile_drawer_includes_children_and_auth(self, client):
        _seed_sample_main_menu()
        response = client.get(f"{reverse('home:index')}?theme=tailwind")
        assert response.status_code == 200
        dom = _inspect_header(response.content.decode("utf-8"))

        drawer_html = " ".join(dom.mobile_drawer_chunks)
        assert "Gestion des Contacts" in drawer_html
        assert "/contact/" in drawer_html
        assert reverse("set_language") in drawer_html
        assert reverse("user_management:login") in drawer_html
        assert reverse("user_management:signup") in drawer_html


@pytest.mark.django_db
class TestMinimalHeaderAndHeroParity:
    """Verify Minimal Semantic dropdown anchoring, mobile drawer, and hero CTA contrast."""

    def test_adapter_tokens_and_minimal_styles_cover_utilities_and_contrast(self):
        adapter = (REPO_ROOT / "static/css/theme-adapter.css").read_text(encoding="utf-8")
        tokens = (REPO_ROOT / "static/css/theme-tokens.css").read_text(encoding="utf-8")
        minimal_css = (
            REPO_ROOT / "templates/themes/minimal/partials/styles.html"
        ).read_text(encoding="utf-8")

        for cls in (
            ".position-relative",
            ".d-inline-flex",
            ".text-nowrap",
            ".flex-shrink-0",
            ".text-white",
            ".text-white-50",
        ):
            assert cls in adapter
        assert "height: 64px;" not in minimal_css.replace("min-height: 64px;", "")
        assert "min-height: 64px;" in minimal_css
        assert "@media (max-width: 1279.98px)" in minimal_css
        assert ".minimal-dropdown" in minimal_css
        assert ".dropdown-panel" in minimal_css
        assert "background: linear-gradient(135deg, #0f172a" in minimal_css
        assert ".btn-hero-cta:focus-visible" in tokens
        assert "rgba(255, 255, 255, 0.16)" in tokens
        assert "outline: 3px solid #ffffff;" in tokens
        assert "!important" not in adapter
        assert "!important" not in tokens

    @pytest.mark.parametrize("lang", ["en", "fr"])
    @pytest.mark.parametrize("route_name", ["home:index", "home:contact"])
    def test_minimal_header_no_nested_header_dropdown_wrappers_and_mobile_toggle(
        self, client, lang, route_name
    ):
        with translation.override(lang):
            response = client.get(f"{reverse(route_name)}?theme=minimal")
        assert response.status_code == 200
        dom = _inspect_header(response.content.decode("utf-8"))

        assert dom.max_header_depth == 1
        assert dom.header_attrs[0].get("id") == "header"
        assert any(
            t == "div" and "minimal-header-inner" in a.get("class", "").split()
            for t, a in dom.elements
        )
        toggles = [
            a for t, a in dom.elements
            if t == "button" and "mobile-menu-toggle" in a.get("class", "").split()
        ]
        assert len(toggles) == 1
        assert toggles[0].get("aria-label")
        assert toggles[0].get("aria-controls") == "minimal-mobile-menu"
        assert any(
            t == "i" and "fa" in a.get("class", "").split()
            and "fa-bars" in a.get(":class", "") and "fa-times" in a.get(":class", "")
            for t, a in dom.elements
        )

        dropdown_triggers = [
            a for t, a in dom.elements
            if t in ("li", "div") and "x-data" in a and "open: false" in a.get("x-data", "")
        ]
        assert len(dropdown_triggers) >= 3
        for attrs in dropdown_triggers:
            cls = set(attrs.get("class", "").split())
            assert {"position-relative", "d-inline-flex"}.issubset(cls)

        active_links = [a for t, a in dom.elements if t == "a" and a.get("aria-current") == "page"]
        assert active_links
        assert any("text-nowrap" in a.get("class", "").split() for a in active_links)

    def test_minimal_mobile_drawer_includes_dynamic_menu_and_auth(self, client):
        _seed_sample_main_menu()
        response = client.get(f"{reverse('home:index')}?theme=minimal")
        assert response.status_code == 200
        drawer_html = " ".join(_inspect_header(response.content.decode("utf-8")).mobile_drawer_chunks)
        assert "Gestion des Contacts" in drawer_html
        assert "/contact/" in drawer_html
        assert reverse("set_language") in drawer_html
        assert reverse("user_management:login") in drawer_html
        assert reverse("user_management:signup") in drawer_html
