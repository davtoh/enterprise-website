"""Shared authorization mixins for ERP staff views."""

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin


class ERPStaffRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Restrict ERP views to active staff users."""

    def test_func(self):
        user = self.request.user
        return bool(user.is_active and user.is_staff)
