// A Helpdesk deep link starts the same draft flow as Create → Task in ERPNext.
(() => {
    const url = new URL(window.location.href);
    const workload = url.searchParams.has("dinext_workload_from_ticket");
    const parameter = workload ? "dinext_workload_from_ticket" : "dinext_task_from_ticket";
    const ticket = url.searchParams.get(parameter);
    if (!/^[0-9]+$/.test(ticket || "")) return;
    const path = workload ? "/app/dinext" : "/app/task";
    // Existing draft links may still point at the Workspace, which loads
    // asynchronously and can read the new Task route as a Workspace name.
    if (!workload && url.pathname === "/app/dinext") {
        url.pathname = path;
        window.location.replace(url);
        return;
    }
    if (url.pathname !== path) return;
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
