const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../helpdesk/public/js/issue_migration/issue.js"), "utf8");

function setup(message) {
    let refresh;
    const visits = [];
    const route = ["Form", "Issue", "ISS-1"];
    const form = { doc: {name: route[2]}, is_dirty: () => false, is_new: () => false };
    let count = 0;
    const frappe = {
        ui: { form: { on: (type, events) => { assert.equal(type, "Issue"); refresh = events.refresh; } } },
        get_route: () => route,
        call: async ({method, args}) => {
            assert.equal(method, "helpdesk.issue_migration.runner.destination");
            assert.equal(args.key, "ISS-1");
            count++;
            return {message};
        }
    };
    vm.runInNewContext(source, {frappe, window: {location: {replace: url => visits.push(url)}}});
    return {refresh: () => refresh(form), form, visits, route, count: () => count};
}

test("an activated customer or agent route replaces the old history entry once", async () => {
    for (const url of ["/helpdesk/my-tickets/13", "/helpdesk/tickets/13"]) {
        const state = setup(url);
        await Promise.all([state.refresh(), state.refresh()]);
        assert.equal(state.count(), 1);
        assert.deepEqual(state.visits, [url]);
    }
});

test("no destination and foreign or malformed paths leave the Issue open", async () => {
    for (const url of [undefined, null, "", "//other/13", "/helpdesk/tickets/1?next=foo", "/helpdesk/tickets/../2"]) {
        const state = setup(url);
        await state.refresh();
        assert.deepEqual(state.visits, []);
    }
});

test("do not navigate away after a route change or an unsaved edit", async () => {
    for (const action of ["navigate", "edit"]) {
        const state = setup("/helpdesk/tickets/13");
        const pending = state.refresh();
        if (action === "navigate") state.route[2] = "ISS-2";
        else state.form.is_dirty = () => true;
        await pending;
        assert.deepEqual(state.visits, []);
    }
});

test("skip unsaved Issues without a server call", async () => {
    for (const flag of ["is_dirty", "is_new"]) {
        const state = setup("/helpdesk/tickets/13");
        state.form[flag] = () => true;
        await state.refresh();
        assert.equal(state.count(), 0);
    }
});
