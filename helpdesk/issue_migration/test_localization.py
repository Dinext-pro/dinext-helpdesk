"""Verify delivery of the Dinext translations through the Helpdesk dictionary."""

import frappe
from frappe.translate import MERGED_TRANSLATION_KEY, get_all_translations
from helpdesk.api.auth import set_user_preferences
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
        assert translations["e.g. 30"] == "Например, 30"
        assert translations["Back to Tickets"] == "К списку заявок"
        assert translations["My Tickets"] == "Мои заявки"
        assert translations["See all {0} tickets"] == "Все заявки ({0})"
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
        assert translations["All categories"] == "Все категории"
        assert translations["Tickets you've recently worked on or viewed"] == (
            "Обращения, которые вы недавно открывали или обрабатывали"
        )
        assert translations["You haven't received any feedback yet"] == "Вы пока не получили отзывов"
        assert translations["Assign by workload"] == "Назначать по загрузке"
        assert "{0}" in translations["Role updated to {0} successfully."]
        assert "{0}" in translations["To set up {0}, enable two-factor authentication and use an app password."]
        assert translations["Could not upload the file."] == "Не удалось загрузить файл."
        assert translations["Please provide a description for the attachments."] == "Добавьте описание к вложениям."
        assert "{0}" in translations["Fill in the {0} field."]
        assert all(f"{{{index}}}" in translations["{0} updated the {1} field to {2}."] for index in range(3))
        assert translations["No ticket activity"] == "За этот период заявок нет"
        assert translations[
            "Based on the selected filters no tickets found. Try adjusting the date range or filters applied."
        ] == "По выбранным фильтрам заявок нет. Измените период или фильтры."
        assert translations["Calendar dates"] == "Даты календаря"
        assert translations["Target is required"] == "Выберите категорию, в которую нужно объединить статьи."
        assert translations["Category is required"] == "Выберите категорию."
        assert translations["Article moved successfully."] == "Статья перемещена."
        assert translations["Select a field"] == "Выберите поле"
        assert translations["Update {0} tickets"] == "Обновить обращения ({0})"
        assert translations["Could not add the comment"] == "Не удалось добавить комментарий"
        assert translations["Instant, top-notch help"] == "Помогли сразу и отлично"
        assert all(token in translations["{0} out of {1}"] for token in ("{0}", "{1}"))
        assert translations["Compared with {0}"] == "Сравнение с периодом «{0}»"
        assert translations["Field is set"] == "Поле заполнено"
        assert translations["Field is not set"] == "Поле не заполнено"
        assert translations["Clear filters"] == "Сбросить фильтры"
        assert translations["Desk workspace"] == "Рабочий стол"
        assert translations["Preferences"] == "Предпочтения"
        assert translations["Tomorrow"] == "Завтра"
        assert translations["And"] == "И"
        assert translations["Call using {0}"] == "Позвонить через {0}"
        assert "{0}" in translations["Priority {0}: Response time is required."]
        assert frappe._("Rate Your Support Experience", lang="ru") == "Оцените качество поддержки"
        assert frappe._("Feedback Rating", lang="ru") == "Оценка обратной связи"
        assert translations["Greater Than or Equal To"] == "Больше или равно"
        assert translations["{0} contains {1}"] == "{0} содержит {1}"
        assert translations["{0}h {1}m"] == "{0} ч {1} мин"
        agent_status = ("Active: The agent is available and working.<br>\n"
                        "Away: The agent is temporarily unreachable.<br>\n"
                        "Unavailable: The agent is off and unavailable.")
        assert translations[agent_status].startswith("Активен: сотрудник на связи")
        assert frappe.db.get_value("HD Ticket", fixture["ticket"], "priority") == "High"
        fields = ["language", "time_zone"]
        peer_preferences = frappe.db.get_value("User", fixture["other"], fields)
        set_user_preferences(language="en", time_zone="UTC")
        assert frappe.db.get_value("User", fixture["owner"], fields) == ("en", "UTC")
        assert frappe.defaults.get_user_default("time_zone") == "UTC"
        assert get_translations().get("Ticket details", "Ticket details") == "Ticket details"
        for language, time_zone in (("unknown-test-language", "UTC"), ("ru", "Unknown/TestZone")):
            try:
                set_user_preferences(language=language, time_zone=time_zone)
            except frappe.ValidationError:
                pass
            else:
                raise AssertionError("Invalid preferences changed the profile")
            assert frappe.db.get_value("User", fixture["owner"], fields) == ("en", "UTC")
        assert frappe.db.get_value("User", fixture["other"], fields) == peer_preferences

        frappe.set_user("Administrator")
        frappe.db.set_value("User", fixture["other"], "language", None)
        site_language = frappe.db.get_single_value("System Settings", "language")
        for user in ("Guest", fixture["other"]):
            frappe.set_user(user)
            assert get_translations() == get_all_translations(site_language)
        return True
    finally:
        frappe.set_user("Administrator")
        frappe.defaults.clear_default("time_zone", parent=fixture["owner"])
        browser.cleanup(fixture["key"])
        frappe.cache.hdel(MERGED_TRANSLATION_KEY, "ru")
