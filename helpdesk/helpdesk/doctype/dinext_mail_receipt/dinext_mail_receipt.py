from frappe.model.document import Document


class DinextMailReceipt(Document):
    """Private delivery ledger. Only unsettled messages retain their MIME bytes."""
