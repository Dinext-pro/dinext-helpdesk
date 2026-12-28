frappe.ui.form.on("Task", {
  async refresh(frm) {
    if (frm.is_new() || frm.doc.type !== "Issue" || frm.doc.custom_linked_issue) return;
    const task = frm.doc.name;
    const {message} = await frappe.call({
      method: "helpdesk.issue_migration.navigation.virtual_task_destination",
      args: {task},
    });
    const route = frappe.get_route();
    if (message && route[0] === "Form" && route[1] === "Task" && route[2] === task) {
      window.location.replace(message);
    }
  },
});
