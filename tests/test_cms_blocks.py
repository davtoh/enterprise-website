from pathlib import Path

from django.conf import settings
import pytest
from wagtail.models import Page, Site

from cms.models import StandardPage
from plugin_registry import registry


def _get_or_create_wagtail_root():
    """Return the default Site's root_page and ensure hostname matches testserver."""
    site = Site.objects.filter(is_default_site=True).first()
    if site is not None:
        if site.hostname != "testserver":
            site.hostname = "testserver"
            site.save()
        return site.root_page
    root = Page.get_first_root_node() or Page.add_root(title="Root", slug="root")
    Site.objects.create(
        hostname="testserver",
        port=80,
        root_page=root,
        is_default_site=True,
        site_name="Test Enterprise Site",
    )
    return root


def _assert_clean_block_templates(*template_names):
    for tpl_name in template_names:
        tpl_src = Path(settings.BASE_DIR, "cms/templates/cms/blocks", tpl_name).read_text(encoding="utf-8")
        assert "!important" not in tpl_src
        assert 'style="' not in tpl_src


def _create_gallery_and_poll_for_theme(theme_name):
    from django.utils import timezone
    from polls.models import Choice, Question
    from video_gallery.models import VideoGallery, VideoItem

    gallery = VideoGallery.objects.create(
        name="CMS Feature Demos",
        slug=f"cms-feature-demos-{theme_name}",
        is_active=True,
        is_public=True,
        requires_staff=False,
    )
    VideoItem.objects.create(
        gallery=gallery,
        title="Public Demo Reel",
        embed_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        is_public=True,
        requires_staff=False,
    )
    VideoItem.objects.create(
        gallery=gallery,
        title="Hidden Staff Clip",
        embed_url="https://www.youtube.com/watch?v=9bZkp7q19f0",
        is_public=False,
        requires_staff=True,
    )

    question = Question.objects.create(
        question_text="Which deployment mode do you prefer?",
        pub_date=timezone.now(),
        opened=True,
    )
    Choice.objects.create(question=question, choice_text="Kubernetes", votes=3)
    Choice.objects.create(question=question, choice_text="Docker Compose", votes=2)
    return gallery, question


def _create_showcase_products_for_theme(theme_name):
    from decimal import Decimal
    from erp.models import Category, Product

    cat = Category.objects.create(name=f"Automation-{theme_name}")
    Product.objects.create(
        sku=f"SHOW-{theme_name}-1",
        name=f"Edge Controller {theme_name}",
        category=cat,
        public_summary="Real-time industrial edge controller.",
        unit_price=Decimal("750.00"),
        is_active=True,
        is_published=True,
    )
    Product.objects.create(
        sku=f"HIDE-{theme_name}-2",
        name=f"Hidden Draft Unit {theme_name}",
        category=cat,
        is_active=True,
        is_published=False,
    )
    return cat


@pytest.mark.django_db
class TestComposablePluginStreamBlocks:
    """Tests for AppPlugin v2 StreamField block registration and multi-theme rendering."""

    def test_registry_get_active_stream_blocks_respects_enabled_state(self):
        from django.core.cache import cache
        from plugin_registry.models import PluginState

        active_names = [name for name, _ in registry.get_active_stream_blocks()]
        assert "video_gallery" in active_names
        assert "poll" in active_names

        PluginState.objects.update_or_create(slug="video_gallery", defaults={"is_enabled": False})
        cache.clear()
        try:
            filtered_names = [name for name, _ in registry.get_active_stream_blocks()]
            assert "video_gallery" not in filtered_names
            assert "poll" in filtered_names
        finally:
            PluginState.objects.filter(slug="video_gallery").delete()
            cache.clear()

    @pytest.mark.parametrize("theme_name", ["bootstrap5", "tailwind", "minimal"])
    def test_standard_page_renders_video_gallery_and_poll_blocks_across_themes(self, client, theme_name):
        gallery, question = _create_gallery_and_poll_for_theme(theme_name)
        root = _get_or_create_wagtail_root()
        page = StandardPage(
            title=f"Showcase {theme_name}",
            slug=f"showcase-{theme_name}",
            intro="Cross-app composable blocks",
            body=[
                ("video_gallery", {"heading": "Featured Videos", "gallery_slug": gallery.slug, "max_items": 3}),
                ("poll", {"heading": "Community Poll", "question_id": question.id}),
            ],
        )
        root.add_child(instance=page)
        page.save_revision().publish()

        response = client.get(f"{page.url}?theme={theme_name}")
        assert response.status_code == 200
        html = response.content.decode("utf-8")
        assert "Featured Videos" in html
        assert "Public Demo Reel" in html
        assert "Hidden Staff Clip" not in html
        assert "Community Poll" in html
        assert "Which deployment mode do you prefer?" in html
        assert "Kubernetes" in html
        assert f"/polls/{question.id}/vote/" in html
        _assert_clean_block_templates("video_gallery_embed_block.html", "poll_embed_block.html")

    @pytest.mark.parametrize("theme_name", ["bootstrap5", "tailwind", "minimal"])
    def test_standard_page_renders_product_showcase_block_across_themes(self, client, theme_name):
        block_names = [name for name, _ in registry.get_active_stream_blocks()]
        assert "product_showcase" in block_names

        cat = _create_showcase_products_for_theme(theme_name)
        root = _get_or_create_wagtail_root()
        page = StandardPage(
            title=f"Catalog {theme_name}",
            slug=f"catalog-{theme_name}",
            intro="ERP Product Showcase",
            body=[
                (
                    "product_showcase",
                    {
                        "heading": "Industrial Catalog",
                        "category_slug": cat.slug,
                        "max_items": 4,
                        "show_prices": True,
                    },
                ),
            ],
        )
        root.add_child(instance=page)
        page.save_revision().publish()

        response = client.get(f"{page.url}?theme={theme_name}")
        assert response.status_code == 200
        html = response.content.decode("utf-8")
        assert "Industrial Catalog" in html
        assert f"Edge Controller {theme_name}" in html
        assert "Real-time industrial edge controller." in html
        assert "750.00" in html
        assert f"Hidden Draft Unit {theme_name}" not in html
        _assert_clean_block_templates("product_showcase_block.html")
