// Keep the Project connection counts and links on the existing Desk dashboard.
(() => {
    function showRows({rows}) {
        const dialog = new frappe.ui.Dialog({
            title: __("Issues"), size: "large",
            fields: [{fieldname:"search", fieldtype:"Data", label:__("Search")},
                {fieldname:"items", fieldtype:"HTML"}],
        });
        const wrapper = dialog.fields_dict.items.$wrapper;
        const count = $("<p>").appendTo(wrapper);
        const table = $("<table class='table table-hover'>").appendTo(wrapper);
        const priority = rows.some(row => "priority" in row);
        const headers = [__("ID"), __("Subject"), __("Status"), ...(priority ? [__("Priority")] : []), __("Created")];
        const head = $("<tr>").appendTo($("<thead>").appendTo(table));
        headers.forEach(label => $("<th>").text(label).appendTo(head));
        const body = $("<tbody>").appendTo(table);
        const values = row => [row.name, row.subject, row.status, ...(priority ? [row.priority] : []), row.creation];
        function render() {
            const query = (dialog.get_value("search") || "").trim().toLocaleLowerCase();
            const filtered = rows.filter(row => values(row).join(" ").toLocaleLowerCase().includes(query));
            count.text(filtered.length + " / " + rows.length);
            body.empty();
            for (const row of filtered) {
                const tr = $("<tr>").appendTo(body);
                const cell = $("<td>").appendTo(tr);
                $("<a>").attr("href", row.url).text(row.name).appendTo(cell);
                values(row).slice(1).forEach(value => $("<td>").text(value || "").appendTo(tr));
            }
        }
        dialog.fields_dict.search.$input.on("input", render);
        render();
        dialog.show();
    }
    function installProjectLinks() {
        const prototype = frappe.ui?.form?.Dashboard?.prototype;
        if (!prototype || prototype.dinextHelpdeskProjectIssues) return;
        prototype.dinextHelpdeskProjectIssues = true;
        // Keep installations that still load the older Projects adapter from replacing this one.
        prototype.dinextProjectIssues = true;
        const originalOpen = prototype.open_document_list;
        const originalBadges = prototype.update_badges;
        const fetchIssues = (project, open_only, details) =>
            frappe.xcall("helpdesk.issue_migration.metrics.project_issues", {project, open_only, details});
        const projectWithHelpdesk = dashboard =>
            frappe.boot?.dinext_helpdesk_project_metrics && dashboard.frm.doctype === "Project" && dashboard.frm.docname;
        prototype.open_document_list = function ($link, showOpen) {
            const project = projectWithHelpdesk(this);
            if (!project || $link.attr("data-doctype") !== "Issue") {
                return originalOpen.call(this, $link, showOpen);
            }
            return fetchIssues(project, !!showOpen, true).then(showRows);
        };
        prototype.update_badges = function (count) {
            const result = originalBadges.call(this, count);
            const project = projectWithHelpdesk(this);
            if (project && $(this.transactions_area).find('.document-link[data-doctype="Issue"]').length) {
                fetchIssues(project, false, false).then(({count: total, open_count}) => {
                    if (projectWithHelpdesk(this) === project) {
                        const link = $(this.transactions_area).find('.document-link[data-doctype="Issue"]');
                        link.find(".count, .open-notification").addClass("hidden");
                        this.set_badge_count_for_external_link("Issue", open_count, total);
                    }
                });
            }
            return result;
        };
    }
    installProjectLinks();
    $(document).one("app_ready", installProjectLinks);
})();
