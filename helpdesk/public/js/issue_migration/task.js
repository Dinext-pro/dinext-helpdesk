// A Helpdesk deep link starts the same draft flow as Create → Task in ERPNext.
(() => {
    const url = new URL(window.location.href);
    const workload = url.searchParams.has("dinext_workload_from_ticket");
    const parameter = workload ? "dinext_workload_from_ticket" : "dinext_task_from_ticket";
    const ticket = url.searchParams.get(parameter);
    if (url.pathname !== "/app/dinext" || !/^[0-9]+$/.test(ticket || "")) return;
    $(document).one("app_ready", () => {
        url.searchParams.delete(parameter);
        delete frappe.route_options?.[parameter];
        window.history.replaceState(window.history.state, "", url);
        frappe.after_ajax(() => workload ? openWorkload(ticket) : frappe.model.open_mapped_doc({
            method: "helpdesk.issue_migration.project.task_draft",
            source_name: ticket,
        }));
    });

    function openWorkload(ticket) {
        if (typeof start_pwa_dialog !== "function") return;
        return frappe.call("helpdesk.issue_migration.project.workload_task_from_ticket", { ticket })
            .then(({ message }) => {
                if (message?.name && message.project) {
                    start_pwa_dialog(() => {}, message);
                } else {
                    frappe.msgprint(__("No workload task is available for this ticket."));
                }
            }).catch(() => {});
    }
})();
