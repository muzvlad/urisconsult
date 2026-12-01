"""
Права ролей в UI.

API проверяет те же правила независимо; здесь они нужны только для того,
чтобы не показывать недоступные кнопки.
"""
ROLE_LABELS = {
    'specialist': 'Специалист',
    'manager': 'Руководство',
    'admin': 'Админ',
}


def can_edit(role: str) -> bool:
    """Можно ли менять карточки, документы и анкеты."""
    return role in ('manager', 'admin')


def is_admin(role: str) -> bool:
    """Доступно ли управление пользователями."""
    return role == 'admin'


def role_label(role: str) -> str:
    """Человекочитаемое название роли."""
    return ROLE_LABELS.get(role, role)


def role_actions(role: str) -> dict:
    """Набор доступных действий; используется для гейтинга кнопок UI."""
    edit = can_edit(role)
    return {
        'view': True,
        'download': True,
        'export': True,
        'edit': edit,
        'hr_add': edit,
        'hr_delete': edit,
        'users': is_admin(role),
    }
