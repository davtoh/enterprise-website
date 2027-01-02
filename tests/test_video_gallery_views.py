import pytest
from django.urls import reverse

from plugin_registry import registry
from video_gallery.models import VideoGallery, VideoItem


@pytest.mark.django_db
class TestVideoGalleryViews:
    """Tests for public views and URLs."""

    @pytest.fixture
    def sample_gallery(self):
        gallery = VideoGallery.objects.create(
            name="Architecture & Engineering",
            slug="architecture-engineering",
            description="Technical architecture walkthroughs and guides.",
            is_active=True,
        )
        VideoItem.objects.create(
            gallery=gallery,
            title="Django Modernization Overview",
            description="Deep dive into Python 3.12 and Django 5.",
            embed_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            is_active=True,
            order=1,
        )
        VideoItem.objects.create(
            gallery=gallery,
            title="Vimeo Showcase Demo",
            description="Interactive presentation.",
            embed_url="https://vimeo.com/76979871",
            is_active=True,
            order=2,
        )
        return gallery

    def test_gallery_list_view(self, client, sample_gallery):
        response = client.get(reverse("video_gallery:gallery_list"))
        assert response.status_code == 200
        content = response.content.decode()
        assert "Media &amp; Video Galleries" in content or "Media & Video Galleries" in content
        assert "Architecture &amp; Engineering" in content or "Architecture & Engineering" in content

    def test_gallery_list_search(self, client, sample_gallery):
        response = client.get(reverse("video_gallery:gallery_list") + "?q=Architecture")
        assert response.status_code == 200
        assert "Architecture &amp; Engineering" in response.content.decode() or "Architecture & Engineering" in response.content.decode()

        response_empty = client.get(reverse("video_gallery:gallery_list") + "?q=NonExistentKeywordXYZ")
        assert response_empty.status_code == 200
        assert "No Video Galleries Found" in response_empty.content.decode()

    def test_gallery_detail_view(self, client, sample_gallery):
        response = client.get(sample_gallery.get_absolute_url())
        assert response.status_code == 200
        content = response.content.decode()
        assert "Architecture &amp; Engineering" in content or "Architecture & Engineering" in content
        assert "Django Modernization Overview" in content
        assert "Vimeo Showcase Demo" in content

    def test_gallery_detail_filter_by_source(self, client, sample_gallery):
        res_yt = client.get(sample_gallery.get_absolute_url() + "?source=youtube")
        assert res_yt.status_code == 200
        content_yt = res_yt.content.decode()
        assert "Django Modernization Overview" in content_yt
        assert "Vimeo Showcase Demo" not in content_yt

        res_vm = client.get(sample_gallery.get_absolute_url() + "?source=vimeo")
        assert res_vm.status_code == 200
        content_vm = res_vm.content.decode()
        assert "Vimeo Showcase Demo" in content_vm
        assert "Django Modernization Overview" not in content_vm

    def test_gallery_detail_404_on_inactive(self, client):
        inactive = VideoGallery.objects.create(name="Draft", slug="draft-gallery", is_active=False)
        response = client.get(reverse("video_gallery:gallery_detail", kwargs={"slug": inactive.slug}))
        assert response.status_code == 404

    def test_gallery_detail_404_on_nonexistent(self, client):
        response = client.get(reverse("video_gallery:gallery_detail", kwargs={"slug": "missing-slug-xyz"}))
        assert response.status_code == 404

    def test_video_modal_view(self, client, sample_gallery):
        video = sample_gallery.videos.first()
        url = reverse("video_gallery:video_modal", kwargs={"pk": video.pk})
        response = client.get(url)
        assert response.status_code == 200
        content = response.content.decode()
        assert video.title in content
        assert "youtube-nocookie.com/embed" in content

    def test_videos_alias_redirect(self, client):
        response = client.get("/videos/")
        assert response.status_code == 302
        assert response.url == "/media/"


@pytest.mark.django_db
class TestVideoGalleryPluginAndAdmin:
    """Tests for AppPlugin and Django Admin registration."""

    def test_plugin_registered(self):
        plugin_cls = registry.get_plugin("video_gallery")
        assert plugin_cls is not None
        assert plugin_cls.name == "video_gallery"
        assert plugin_cls.icon == "fa fa-video-camera"

        menu_items = plugin_cls.get_menu_items()
        assert len(menu_items) == 1
        assert menu_items[0].label == "Media Gallery"
        assert menu_items[0].url_name == "video_gallery:gallery_list"

    def test_admin_previews(self, admin_client):
        gallery = VideoGallery.objects.create(name="Admin Gallery", slug="admin-gallery")
        video = VideoItem.objects.create(
            gallery=gallery,
            title="Admin Video Test",
            embed_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )

        res_gallery_list = admin_client.get(reverse("admin:video_gallery_videogallery_changelist"))
        assert res_gallery_list.status_code == 200
        assert "Admin Gallery" in res_gallery_list.content.decode()

        res_video_list = admin_client.get(reverse("admin:video_gallery_videoitem_changelist"))
        assert res_video_list.status_code == 200
        assert "Admin Video Test" in res_video_list.content.decode()
        assert "img.youtube.com" in res_video_list.content.decode()

        res_video_change = admin_client.get(reverse("admin:video_gallery_videoitem_change", args=[video.pk]))
        assert res_video_change.status_code == 200
        assert "Live Player Preview" in res_video_change.content.decode()


@pytest.mark.django_db
class TestVideoGalleryStaffIsolation:
    """Tests for public vs. staff-only gallery, video, and SecurityEvent evidence isolation."""

    @staticmethod
    def _make_video(gallery, title, url, is_public, requires_staff):
        return VideoItem.objects.create(
            gallery=gallery,
            title=title,
            embed_url=url,
            is_public=is_public,
            requires_staff=requires_staff,
        )

    @pytest.fixture
    def isolation_data(self):
        from intelligent_tracker_hub.models import SecurityEvent

        pub_g = VideoGallery.objects.create(
            name="Public Showcase", slug="public-showcase", is_active=True, is_public=True, requires_staff=False
        )
        staff_g = VideoGallery.objects.create(
            name="Staff Security Archive", slug="staff-security-archive", is_active=True, is_public=False, requires_staff=True
        )
        pub_v = self._make_video(pub_g, "Public Product Tour", "https://www.youtube.com/watch?v=dQw4w9WgXcQ", True, False)
        priv_v = self._make_video(pub_g, "Internal Draft Clip", "https://www.youtube.com/watch?v=9bZkp7q19f0", False, False)
        staff_v = self._make_video(pub_g, "Staff Briefing Clip", "https://vimeo.com/76979871", True, True)
        ev_v = self._make_video(pub_g, "Gate Intrusion Evidence", "https://cdn.example.com/evidence.mp4", True, False)
        SecurityEvent.objects.create(camera_id="cam-gate-01", video_evidence=ev_v)
        staff_item = self._make_video(staff_g, "Vault Camera Clip", "https://cdn.example.com/vault.mp4", False, True)
        return {
            "public_gallery": pub_g,
            "staff_gallery": staff_g,
            "public_video": pub_v,
            "private_video": priv_v,
            "staff_video": staff_v,
            "evidence_video": ev_v,
            "staff_gallery_item": staff_item,
        }

    def test_public_videos_helper_isolation(self, isolation_data):
        assert list(isolation_data["public_gallery"].public_videos()) == [isolation_data["public_video"]]
        assert list(isolation_data["staff_gallery"].public_videos()) == []

    def test_anonymous_user_isolation(self, client, isolation_data):
        res_list = client.get(reverse("video_gallery:gallery_list"))
        assert res_list.status_code == 200
        list_html = res_list.content.decode()
        assert "Public Showcase" in list_html
        assert "Staff Security Archive" not in list_html

        res_detail = client.get(isolation_data["public_gallery"].get_absolute_url())
        assert res_detail.status_code == 200
        detail_html = res_detail.content.decode()
        assert "Public Product Tour" in detail_html
        assert "Internal Draft Clip" not in detail_html
        assert "Staff Briefing Clip" not in detail_html
        assert "Gate Intrusion Evidence" not in detail_html
        assert client.get(isolation_data["staff_gallery"].get_absolute_url()).status_code == 404

        assert client.get(reverse("video_gallery:video_modal", args=[isolation_data["public_video"].pk])).status_code == 200
        assert client.get(reverse("video_gallery:video_modal", args=[isolation_data["private_video"].pk])).status_code == 404
        assert client.get(reverse("video_gallery:video_modal", args=[isolation_data["staff_video"].pk])).status_code == 404
        assert client.get(reverse("video_gallery:video_modal", args=[isolation_data["evidence_video"].pk])).status_code == 404

    def test_staff_user_sees_all_active_galleries_and_evidence(self, admin_client, isolation_data):
        staff_list_html = admin_client.get(reverse("video_gallery:gallery_list")).content.decode()
        assert "Public Showcase" in staff_list_html
        assert "Staff Security Archive" in staff_list_html

        staff_detail_html = admin_client.get(isolation_data["public_gallery"].get_absolute_url()).content.decode()
        assert "Gate Intrusion Evidence" in staff_detail_html
        assert "Staff Briefing Clip" in staff_detail_html
        assert admin_client.get(isolation_data["staff_gallery"].get_absolute_url()).status_code == 200
        assert admin_client.get(reverse("video_gallery:video_modal", args=[isolation_data["evidence_video"].pk])).status_code == 200
        assert admin_client.get(reverse("video_gallery:video_modal", args=[isolation_data["staff_gallery_item"].pk])).status_code == 200


@pytest.mark.django_db
class TestVideoGalleryReferrerPolicy:
    """OBS-008: Ensure strict-origin-when-cross-origin across Django, Nginx, and all 3 embed iframes."""

    def test_settings_and_nginx_referrer_policy(self, client):
        from pathlib import Path
        from django.conf import settings

        assert settings.SECURE_REFERRER_POLICY == "strict-origin-when-cross-origin"

        response = client.get(reverse("video_gallery:gallery_list"))
        assert response.status_code == 200
        assert response.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"

        nginx_conf = Path(settings.BASE_DIR) / "nginx" / "templates" / "default.conf.template"
        nginx_text = nginx_conf.read_text(encoding="utf-8")
        assert 'add_header Referrer-Policy "strict-origin-when-cross-origin" always;' in nginx_text
        assert 'add_header Referrer-Policy "same-origin"' not in nginx_text

    def test_all_three_rendered_iframes_include_referrerpolicy(self, client, admin_client):
        gallery = VideoGallery.objects.create(
            name="Referrer Policy Gallery",
            slug="referrer-policy-gallery",
            is_active=True,
        )
        video = VideoItem.objects.create(
            gallery=gallery,
            title="YouTube Embed Test",
            embed_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            is_active=True,
        )

        # 1. Gallery detail modal shell (player_modal.html)
        detail_res = client.get(gallery.get_absolute_url())
        assert detail_res.status_code == 200
        detail_html = detail_res.content.decode()
        assert 'id="modalIframePlayer"' in detail_html
        assert 'referrerpolicy="strict-origin-when-cross-origin"' in detail_html

        # 2. AJAX modal partial (player_modal_content.html)
        modal_res = client.get(reverse("video_gallery:video_modal", kwargs={"pk": video.pk}))
        assert modal_res.status_code == 200
        modal_html = modal_res.content.decode()
        assert "youtube-nocookie.com/embed" in modal_html
        assert 'referrerpolicy="strict-origin-when-cross-origin"' in modal_html

        # 3. Django Admin preview (VideoItemAdmin.embed_player_preview)
        admin_res = admin_client.get(reverse("admin:video_gallery_videoitem_change", args=[video.pk]))
        assert admin_res.status_code == 200
        admin_html = admin_res.content.decode()
        assert "youtube-nocookie.com/embed" in admin_html
        assert 'referrerpolicy="strict-origin-when-cross-origin"' in admin_html
