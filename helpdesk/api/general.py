from functools import lru_cache

import frappe
from frappe.gettext.translate import get_catalog
from frappe.translate import get_all_translations, get_parent_language


@lru_cache(maxsize=1)
def russian_catalog():
    # Some deployments build Helpdesk assets without compiling the PO catalog.
    translations = {}
    for message in get_catalog("helpdesk", "ru"):
        if (not isinstance(message.id, str) or not message.id or message.fuzzy
                or not isinstance(message.string, str) or not message.string):
            continue
        key = f"{message.id}:{message.context}" if message.context else message.id
        translations[key] = message.string
    return translations


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_translations():
    language = None
    if frappe.session.user != "Guest":
        language = frappe.db.get_value("User", frappe.session.user, "language")
    if not language:
        language = frappe.db.get_single_value("System Settings", "language")
    translations = get_all_translations(language)
    if language == "ru" or (language and get_parent_language(language) == "ru"):
        return {**russian_catalog(), **translations}
    return translations
