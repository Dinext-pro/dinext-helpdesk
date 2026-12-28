from frappe.model.document import Document


class DinextIssueRun(Document):
    """Operator-only batch checkpoints, written in the same transaction as the pairs."""
