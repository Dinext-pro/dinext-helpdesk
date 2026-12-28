"""Shared calendar and link policies for activated Issue references."""


def overdue(status, previous, deadline, expected, now):
    if status in ("Closed", "Resolved"):
        return False
    return bool(previous or (deadline and deadline < now) or (expected and expected < now.date()))


def target_path(ticket_id, agent):
    if not isinstance(ticket_id, str) or not ticket_id.isascii() or not ticket_id.isdecimal():
        return None
    page = "tickets" if agent else "my-tickets"
    return f"/helpdesk/{page}/{ticket_id}"


def legacy_key(path):
    """Werkzeug request paths are already URL-decoded."""
    for prefix in ("/app/issue/", "/issues/", "/support-teaching/"):
        if path.startswith(prefix):
            key = path[len(prefix):].removesuffix("/")
            if prefix != "/app/issue/":
                key = key.removesuffix("/edit")
            if key not in ("", ".", "..", "new", "list") and "/" not in key and "\\" not in key:
                return key
            return None
