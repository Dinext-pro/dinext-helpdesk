// Run with a fresh synthetic browser.seed fixture passed via stdin.
const { chromium } = require("playwright");
const fs = require("node:fs");
const data = JSON.parse(fs.readFileSync(0, "utf8").trim().split("\n").pop());
const root = "http://localhost:8000";
const assert = require("node:assert/strict");

(async () => {
    const browser = await chromium.launch({headless: true, executablePath: process.env.CHROME_BIN});
    const context = await browser.newContext({baseURL: root});
    const page = await context.newPage();
    page.setDefaultTimeout(180000);
    const css = new Map();
    page.on("pageerror", err => console.log("Browser error:", err.name, err.message.slice(0, 110)));
    page.on("response", async r => {
        const url = new URL(r.url());
        if (url.pathname.endsWith(".css")) css.set(url.pathname, r.status());
        if (url.pathname.includes("migration.runner") || r.status() >= 400)
            console.log("Response", url.pathname, r.status());
        if (r.status() >= 400 && url.pathname.endsWith("frappe.desk.reportview.get")) {
            const args = new URLSearchParams(r.request().postData() || url.search);
            const body = await r.json().catch(() => ({}));
            console.log("Desk list", args.get("doctype"), body.exc_type,
                String(body.exception || "").replace(/[\w.+-]+@[\w.-]+/g, "<user>").slice(0, 165));
            if (args.get("doctype") === "Issue") {
                console.log("Issue fields", String(args.get("fields")).slice(0, 800));
                console.log("permission traceback", (String(body.exc).match(/[\w_]+\.py.{1,6}line \d+, in \w+/g) || []).slice(-7));
                console.log("filter fields", JSON.parse(args.get("filters") || "[]").map(row => row[1]));
            }
        }
    });
    const get = async path => {
        for (let attempt = 0; ; attempt++) {
            const result = await page.goto(path, {waitUntil: "domcontentloaded", timeout:180000});
            if (result.ok()) return;
            if (attempt > 0 || ![502, 504].includes(result.status())) {
                assert.fail("Bad Desk response " + result.status());
            }
            console.log("Retry GET after gateway error", result.status());
        }
    };
    try {
        const login = await context.request.post("/api/method/login",
            {form: {usr: data.owner, pwd: data.password}, timeout:180000});
        assert.equal(login.status(), 200);
        console.log("login OK");
        const lookup = await context.request.get("/api/method/helpdesk.issue_migration.runner.destination",
            {params:{key:data.key}});
        const target = (process.argv.includes("--agent") ? "/helpdesk/tickets/" : "/helpdesk/my-tickets/") + data.ticket;
        assert.equal(lookup.status(), 200);
        const destination = (await lookup.json()).message;
        if (process.argv.includes("--disabled")) assert.ok(!destination);
        else assert.equal(destination, target);
        if (process.argv.includes("--agent") && !process.argv.includes("--disabled")) {
            const details = await context.request.get("/api/method/helpdesk.api.ticket.project_context",
                {params:{ticket:data.ticket},timeout:180000});
            assert.equal(details.status(),200);
            const project = (await details.json()).message;
            assert.equal(project.issue,data.key);
            assert.equal(project.project,data.key);
            assert.equal(project.can_edit_date,false);
            console.log("read-only project context OK");
        }
        if (!["--disabled", "--list", "--form"].some(flag => process.argv.includes(flag))) {
            const result = await context.request.get("/app/issue/"+data.key,
                {maxRedirects:0, timeout:180000});
            console.log("Legacy card",result.status(),result.headers().location);
            assert.equal(result.status(),302);
            assert.equal(result.headers().location,target);
            assert.match(result.headers()["cache-control"],/no-store/);
            await get("/app/issue/"+data.key);
            await page.waitForURL(root+target);
            await page.getByText(data.key, {exact:false}).first().waitFor({state:"visible"});
            console.log("card OK");
        }
        await get("/app/dinext");
        await page.locator(".navbar").first().waitFor({state:"visible"});
        const styled = await page.evaluate(() => {
            const links = [...document.querySelectorAll('link[rel=stylesheet]')];
            return {applied:links.filter(x => x.sheet).length,total:links.length,
                display:getComputedStyle(document.querySelector(".navbar")).display};
        });
        console.log("Desktop CSS",styled, "failed", [...css.values()].filter(v=>v>=400).length);
        assert.ok(styled.total > 0 && styled.total === styled.applied && styled.display === "flex");
        assert.ok([...css.values()].every(v => v < 400));
        await page.waitForFunction(() => window.frappe?.set_route && window.frappe?.boot?.user);
        if (process.argv.includes("--bookmark")) return;
        if (process.argv.includes("--disabled")) {
            await get("/app/issue/"+data.key);
            await page.waitForFunction(key => window.cur_frm?.doc?.name === key, data.key);
            assert.equal(new URL(page.url()).pathname, "/app/issue/"+data.key);
            console.log("Issue restored");
        } else {
            if (process.argv.includes("--form")) {
                await page.evaluate(key => { frappe.set_route("Form", "Issue", key); }, data.key);
            } else {
                await page.evaluate(() => { frappe.set_route("List", "Issue", "List"); });
                await page.waitForURL(url => url.pathname.startsWith("/app/issue"));
                const row = page.locator(".list-row").filter({hasText:data.key}).first();
                await row.locator('a[href*="/issue/'+data.key+'"]').first().click();
            }
            await page.waitForURL(root+target, {waitUntil:"domcontentloaded"});
            await page.getByText(data.key, {exact:false}).first().waitFor({state:"visible"});
            console.log(process.argv.includes("--form") ? "SPA form OK" : "list OK");
        }
    } catch (err) {
        console.error(err.name, err.message.slice(0, 180),new URL(page.url()).pathname);
        console.log(await page.evaluate(() => ({form:window.cur_frm?.doctype,dirty:window.cur_frm?.is_dirty(),
            route:window.frappe?.get_route?.()?.slice(0,2),error:document.querySelector(".modal-title")?.textContent?.slice(0,60)})).catch(()=>null));
        process.exitCode=1;
    } finally {
        await page.close().catch(()=>{});
        await context.request.get("/api/method/logout").catch(()=>{});
        await browser.close();
    }
})();
