"""Exact source keys from Dinext Projects fixtures and ERP Issue.status."""
VALUES = {
    "issue_type": ("ticket_type", {"ЗНО": "ЗНО", "ЗНИ": "ЗНИ", "Инцидент": "Incident"}),
    "priority": ("priority", {"Низкий": "Low", "Средний": "Medium", "Высокий": "High"}),
    "status": ("status", {k: k for k in ("Open", "Replied", "On Hold", "Resolved", "Closed")}),
    "identification_type": ("identification_type", {"Номер Service Desk": "Номер Service Desk"}),
}


def shipped(field):
    return tuple(VALUES[field][1])


def project_values(source):
    mapped, unsupported = {}, {}
    for field, value in source.items():
        target, options = VALUES[field]
        if value in options:
            mapped[target] = options[value]
        else:
            unsupported[field] = value
    return mapped, unsupported


def restore_values(target):
    return {
        field: {v: k for k, v in options.items()}[target[key]]
        for field, (key, options) in VALUES.items() if key in target
    }
