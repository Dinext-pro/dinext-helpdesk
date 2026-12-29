"""Scoped import. Never enable site-wide ERPNext sync or infer membership from email."""
import frappe

from .runner import JOURNAL, digest

HD = "HD Customer"


def resolve(source, pair, *, dry_run=False):
    if pair and source != frappe.parse_json(pair.archive)["source"].get("customer"):
        raise frappe.ValidationError("Customer changed during transfer")
    if not source:
        return None, None
    fields = ["customer_name", "customer_type"]
    if frappe.get_meta("Customer").has_field("hd_customer"):
        fields.append("hd_customer")
    erp = frappe.db.get_value("Customer", source, fields, as_dict=True, for_update=True)
    if not erp:
        raise frappe.ValidationError("Referenced ERP customer does not exist")
    matches = frappe.get_all(HD, filters={"erpnext_customer": source}, pluck="name", limit=2)
    if len(matches) > 1 or (erp.get("hd_customer") and matches != [erp.hd_customer]):
        raise frappe.ValidationError("Conflicting customer links")
    if matches:
        target = matches[0]
        if pair and pair.hd_customer != target:
            raise frappe.ValidationError("Changed HD customer reference")
        fingerprint = frappe.db.get_value(JOURNAL, {"hd_customer": target}, "created_customer_hash")
        return target, fingerprint
    if pair or not erp.customer_name or frappe.db.exists(HD, erp.customer_name):
        raise frappe.ValidationError("Customer requires explicit linking")
    if frappe.db.get_single_value("ERPNext HD Settings", "enabled"):
        raise frappe.ValidationError("Resolve unsynchronized customer before transfer")
    if dry_run:
        return None, None
    # No controller events for history. Only the source-facing HD reference is populated.
    customer = frappe.get_doc(doctype=HD, name=erp.customer_name, customer_name=erp.customer_name,
                              customer_type=erp.customer_type, erpnext_customer=source)
    customer.db_insert()
    return customer.name, digest(frappe.get_doc(HD, customer.name).as_dict())


def release(pair):
    if not pair.created_customer_hash or frappe.db.exists(JOURNAL, {"hd_customer": pair.hd_customer}):
        return
    from frappe.model.delete_doc import check_if_doc_is_linked, check_if_doc_is_dynamically_linked

    doc = frappe.get_doc(HD, pair.hd_customer, for_update=True)
    if digest(doc.as_dict()) != pair.created_customer_hash:
        raise frappe.ValidationError("Imported customer has subsequent changes")
    if frappe.get_meta("Customer").has_field("hd_customer") and frappe.db.exists(
        "Customer", {"hd_customer": doc.name}
    ):
        raise frappe.ValidationError("Customer has acquired an ERP link")
    check_if_doc_is_linked(doc)
    check_if_doc_is_dynamically_linked(doc)
    # HD Customer.on_trash can delete the ERP customer. Never cascade on rollback.
    frappe.db.delete(HD, {"name": doc.name})
