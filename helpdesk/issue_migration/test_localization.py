"""Verify delivery of the Dinext translations through the Helpdesk dictionary."""

import frappe
from frappe.translate import MERGED_TRANSLATION_KEY, get_all_translations
from helpdesk.api.general import get_translations

from . import browser


def run():
    fixture = browser.seed()
    try:
        browser.set_language(fixture["key"], "ru")
        frappe.set_user(fixture["owner"])
        frappe.cache.hdel(MERGED_TRANSLATION_KEY, "ru")
        translations = get_translations()
        assert translations["Ticket details"] == "Сведения об обращении"
        assert translations["A short description"] == "Краткое описание"
        assert translations["A workday with this name already exists"] == "Рабочий день с таким названием уже существует"
        assert translations["Help center"] == "Справочный центр"
        assert "{0}" in translations["Complete {0} first."]
        assert translations["Invalid expected resolution date"] == "Проверьте плановый срок решения."
        assert "{0}" in translations["Bulk reply sent successfully to {0} tickets."]
        assert translations["Favicon"] == "Значок сайта"
        assert "{0}" in translations["Automatically closed after {0} days in Replied."]
        assert translations["Complete the linked tasks before closing this ticket."] == (
            "Завершите связанные задачи перед закрытием обращения."
        )
        assert translations["{0} views"] == "Просмотров — {0}"
        assert translations["Create Category"] == "Создать категорию"
        assert translations["Article published successfully."] == "Статья опубликована."
        assert translations["Article unpublished successfully."] == "Публикация статьи отменена."
        assert translations["Policy name"] == "Название правила SLA"
        assert translations["Account SID is required"] == "Укажите идентификатор аккаунта."
        assert translations["Personal number is required"] == "Укажите личный номер телефона."
        assert frappe.db.get_value("HD Ticket", fixture["ticket"], "priority") == "High"
        frappe.set_user("Administrator")
        browser.set_language(fixture["key"], "en")
        frappe.set_user(fixture["owner"])
        assert get_translations().get("Ticket details", "Ticket details") == "Ticket details"

        frappe.set_user("Administrator")
        frappe.db.set_value("User", fixture["other"], "language", None)
        site_language = frappe.db.get_single_value("System Settings", "language")
        for user in ("Guest", fixture["other"]):
            frappe.set_user(user)
            assert get_translations() == get_all_translations(site_language)
        return True
    finally:
        frappe.set_user("Administrator")
        browser.cleanup(fixture["key"])
        frappe.cache.hdel(MERGED_TRANSLATION_KEY, "ru")
