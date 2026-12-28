"""View, API, admin, and plugin registry tests for task_runner."""

import pytest
from unittest.mock import patch
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.urls import reverse

from plugin_registry import registry
from task_runner.models import TaskJob

User = get_user_model()


@pytest.fixture
def staff_user(db):
    return User.objects.create_user(
        username="admin_tester",
        email="admin@example.com",
        password="TestPassword123!",
        is_staff=True,
    )


@pytest.fixture
def regular_user(db):
    return User.objects.create_user(
        username="regular_tester",
        email="user@example.com",
        password="TestPassword123!",
        is_staff=False,
    )


@pytest.fixture
def sample_job(db, staff_user):
    return TaskJob.objects.create(
        task_id="test-task-uuid-1234",
        name="Sample Background Task",
        status=TaskJob.Status.PENDING,
        progress=0,
        log_output="Task registered.",
        created_by=staff_user,
    )


@pytest.mark.django_db
class TestTaskRunnerViewsAndTemplateTags:
    """Tests for staff views, JSON status API, task launching, and template widget."""

    def test_task_list_permissions(self, client, regular_user, staff_user, sample_job):
        url = reverse("task_runner:list")

        res = client.get(url)
        assert res.status_code == 302
        assert "/accounts/login" in res.url

        client.force_login(regular_user)
        res = client.get(url)
        assert res.status_code == 403

        client.force_login(staff_user)
        res = client.get(url)
        assert res.status_code == 200
        assert "Background Task Runner" in res.content.decode()
        assert sample_job.name in res.content.decode()

    def test_task_list_filtering_and_search(self, client, staff_user, sample_job):
        client.force_login(staff_user)
        url = reverse("task_runner:list")

        res = client.get(f"{url}?q=Sample")
        assert sample_job.name in res.content.decode()

        res = client.get(f"{url}?q=NonexistentQueryXYZ")
        assert sample_job.name not in res.content.decode()

        res = client.get(f"{url}?status=PENDING")
        assert sample_job.name in res.content.decode()

        res = client.get(f"{url}?status=SUCCESS")
        assert sample_job.name not in res.content.decode()

    def test_task_detail_view(self, client, staff_user, sample_job):
        client.force_login(staff_user)
        url = reverse("task_runner:detail", kwargs={"task_id": sample_job.task_id})
        res = client.get(url)
        assert res.status_code == 200
        assert sample_job.name in res.content.decode()
        assert sample_job.task_id in res.content.decode()

        bad_url = reverse("task_runner:detail", kwargs={"task_id": "nonexistent-id"})
        assert client.get(bad_url).status_code == 404

    def test_task_status_json_api(self, client, staff_user, regular_user, sample_job):
        url = reverse("task_runner:status", kwargs={"task_id": sample_job.task_id})
        assert client.get(url).status_code == 403
        client.force_login(regular_user)
        assert client.get(url).status_code == 403

        client.force_login(staff_user)
        res = client.get(url)
        assert res.status_code == 200
        data = res.json()
        assert data["task_id"] == sample_job.task_id
        assert data["status"] == "PENDING"
        assert data["progress"] == 0

        bad_url = reverse("task_runner:status", kwargs={"task_id": "bad-id"})
        assert client.get(bad_url).status_code == 404

    @patch("task_runner.views.run_auto_translate.apply_async")
    @patch("task_runner.views.run_collectstatic.apply_async")
    @patch("task_runner.views.run_external_script.apply_async")
    def test_task_trigger_view(self, mock_script, mock_collect, mock_translate, client, staff_user):
        client.force_login(staff_user)
        url = reverse("task_runner:trigger")

        res = client.post(url, {"task_type": "auto_translate", "lang": "es", "backend": "mymemory"})
        assert res.status_code == 302
        mock_translate.assert_called_once()

        res = client.post(url, {"task_type": "collectstatic"})
        assert res.status_code == 302
        mock_collect.assert_called_once()

        res = client.post(url, {"task_type": "external_script", "command": "python --version"})
        assert res.status_code == 302
        mock_script.assert_called_once()

        res = client.post(url, {"task_type": "unknown_xyz"})
        assert res.status_code == 302
        assert res.url == reverse("task_runner:list")

    def test_task_progress_widget_template_tag(self, sample_job):
        t = Template("{% load task_runner_tags %}{% task_progress_widget task_id %}")
        c = Context({"task_id": sample_job.task_id})
        rendered = t.render(c)

        assert f'id="task-widget-{sample_job.task_id}"' in rendered
        assert f'id="bar-{sample_job.task_id}"' in rendered
        assert f'id="console-{sample_job.task_id}"' in rendered
        assert "ws/tasks/" in rendered

    def test_plugin_registry_celery_task_integration(self):
        plugin = registry.get_plugin("task_runner")
        assert plugin is not None
        assert "task_runner.run_auto_translate" in plugin.get_tasks()
        assert "task_runner.run_collectstatic" in plugin.get_tasks()
        assert "task_runner.run_external_script" in plugin.get_tasks()

        all_tasks = registry.get_all_tasks()
        assert "task_runner" in all_tasks
        assert "task_runner.run_auto_translate" in all_tasks["task_runner"]

    @patch("task_runner.admin.run_external_script.apply_async")
    def test_admin_launch_script_view(self, mock_apply, client, staff_user, sample_job):
        staff_user.is_superuser = True
        staff_user.save()
        client.force_login(staff_user)
        url = reverse("admin:task_runner_launch_script")

        get_res = client.get(url)
        assert get_res.status_code == 200
        assert b"Queue External Script in Background" in get_res.content

        post_res = client.post(url, {"command": "python manage.py check"})
        assert post_res.status_code == 302
        assert "/admin/task_runner/taskjob/" in post_res.url
        mock_apply.assert_called_once()

        changelist_url = reverse("admin:task_runner_taskjob_changelist")
        action_res = client.post(changelist_url, {
            "action": "action_run_external_script",
            admin.helpers.ACTION_CHECKBOX_NAME: [sample_job.pk],
        })
        assert action_res.status_code == 302
        assert action_res.url == url
