frappe.ui.form.on("Issue", {
    async refresh(frm) {
        const key = frm.doc.name;
        if (frm.is_new() || frm.is_dirty() || frm.__dinext_lookup === key) return;
        frm.__dinext_lookup = key;
        try {
            const { message } = await frappe.call({
                method: "helpdesk.issue_migration.runner.destination",
                args: { key },
                type: "POST",
            });
            const [page, type, current] = frappe.get_route();
            if (page === "Form" && type === "Issue" && current === key &&
                frm.doc.name === key && !frm.is_dirty() &&
                typeof message === "string" && /^\/helpdesk\/(my-)?tickets\/[0-9]+$/.test(message)) {
                window.location.replace(message);
            }
        } finally {
            if (frm.__dinext_lookup === key) delete frm.__dinext_lookup;
        }
    },
});
