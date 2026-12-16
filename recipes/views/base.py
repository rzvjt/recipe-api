from recipes.permissions import is_admin


class ActionConfigMixin:
    """
    Per-action permissions and throttles for viewsets:

        permission_classes_by_action = {'ban': [IsAdminOrModerator]}
        throttle_classes_by_action = {'report': [ReportQuota]}

    Actions not listed use the view's permission_classes / throttle_classes.
    """

    permission_classes_by_action: dict = {}
    throttle_classes_by_action: dict = {}

    def get_permissions(self):
        classes = self.permission_classes_by_action.get(self.action, self.permission_classes)
        return [permission() for permission in classes]

    def get_throttles(self):
        classes = self.throttle_classes_by_action.get(self.action, self.throttle_classes)
        return [throttle() for throttle in classes]


def actor(request) -> str:
    """Who performed a staff action, for the logs."""
    return 'admin' if is_admin(request) else str(request.user.pk)
