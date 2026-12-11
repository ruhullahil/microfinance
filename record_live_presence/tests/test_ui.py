from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestRecordPresenceUI(HttpCase):

    def test_avatars_and_editing_flag(self):
        self.env["record.presence.model"].with_context(active_test=False).search([]).unlink()
        self.env["record.presence.model"].create({
            "model_id": self.env["ir.model"]._get_id("res.partner"),
        })
        other = new_test_user(self.env, login="presence_other", name="Other Viewer",
                              groups="base.group_user")
        partner = self.env["res.partner"].create({"name": "Presence UI"})
        # another user already has the record open
        Presence = self.env["record.presence"].with_user(other)
        Presence._join(Presence._get_target_record("res.partner", partner.id), "other-tab")

        code = """
        (async () => {
            const wait = (check, label) => new Promise((resolve, reject) => {
                const start = Date.now();
                const timer = setInterval(() => {
                    const res = check();
                    if (res) { clearInterval(timer); resolve(res); }
                    else if (Date.now() - start > 20000) {
                        clearInterval(timer); reject(new Error("timeout: " + label));
                    }
                }, 100);
            });
            const callKw = (model, method, args, kwargs = {}) => fetch("/web/dataset/call_kw", {
                method: "POST", headers: {"Content-Type": "application/json"},
                body: JSON.stringify({jsonrpc: "2.0", method: "call", params: {model, method, args, kwargs}}),
            }).then(r => r.json()).then(r => r.result);

            const avatar = await wait(() => document.querySelector(".o_record_presence_avatar"), "avatar");
            if (!avatar.dataset.tooltip.includes("Other Viewer")) {
                throw new Error("bad tooltip: " + avatar.dataset.tooltip);
            }
            if (document.querySelector(".o_notification")) {
                throw new Error("presence must not show any notification");
            }
            if (document.querySelectorAll(".o_record_presence_avatar").length !== 1) {
                throw new Error("current user must not be displayed");
            }
            const input = document.querySelector(".o_field_widget[name=name] input, .o_field_widget[name=name] textarea");
            input.value = "Presence UI edited";
            input.dispatchEvent(new Event("input", {bubbles: true}));
            input.dispatchEvent(new Event("change", {bubbles: true}));
            await wait(async () => false, "noop").catch(() => {});
            console.log("test successful");
        })().catch((e) => console.error(e.message || e));
        """
        # shorter wait: the "noop" wait above is replaced below
        code = code.replace('await wait(async () => false, "noop").catch(() => {});', """
            const ok = await (async () => {
                for (let i = 0; i < 100; i++) {
                    const rows = await callKw("record.presence", "search_read",
                        [[["user_id", "=", ADMIN_UID], ["is_editing", "=", true]]],
                        {fields: ["id"]});
                    if (rows && rows.length) { return true; }
                    await new Promise(r => setTimeout(r, 100));
                }
                return false;
            })();
            if (!ok) { throw new Error("editing flag not sent to the server"); }
            document.querySelector(".o_form_button_save").click();
            for (let i = 0; i < 100; i++) {
                const [p] = await callKw("res.partner", "read", [[PARTNER_ID], ["name"]]);
                if (p.name === "Presence UI edited") { break; }
                if (i === 99) { throw new Error("record not saved"); }
                await new Promise(r => setTimeout(r, 100));
            }
            for (let i = 0; i < 100; i++) {
                const rows = await callKw("record.presence", "search_read",
                    [[["user_id", "=", ADMIN_UID], ["is_editing", "=", true]]], {fields: ["id"]});
                if (rows && !rows.length) { break; }
                if (i === 99) { throw new Error("editing flag not cleared after save"); }
                await new Promise(r => setTimeout(r, 100));
            }
        """)
        code = code.replace("PARTNER_ID", str(partner.id))
        code = code.replace("ADMIN_UID", str(self.env.ref("base.user_admin").id))
        self.browser_js(f"/odoo/res.partner/{partner.id}", code, login="admin", timeout=60)

    def test_avatars_on_copied_form_template(self):
        """Forms whose template is a primary copy of ``web.FormView`` made by a
        module loaded after this one (e.g. project tasks, through
        ``resource.FormViewWithHtmlExpander``) must show the avatars too."""
        if "project.task" not in self.env:
            self.skipTest("needs the project app")
        self.env["record.presence.model"].with_context(active_test=False).search([]).unlink()
        self.env["record.presence.model"].create({
            "model_id": self.env["ir.model"]._get_id("project.task"),
        })
        other = new_test_user(self.env, login="presence_other", name="Other Viewer",
                              groups="base.group_user,project.group_project_user")
        project = self.env["project.project"].create({"name": "Helpdesk"})
        task = self.env["project.task"].create({"name": "Ticket", "project_id": project.id})
        Presence = self.env["record.presence"].with_user(other)
        Presence._join(Presence._get_target_record("project.task", task.id), "other-tab")
        self.browser_js(f"/odoo/project.task/{task.id}", """
            (async () => {
                const start = Date.now();
                while (!document.querySelector(".o_record_presence_avatar")) {
                    if (Date.now() - start > 20000) {
                        throw new Error("no presence avatar on the task form");
                    }
                    await new Promise((r) => setTimeout(r, 100));
                }
                if (document.querySelectorAll(".o_record_presence").length !== 1) {
                    throw new Error("the avatars must be rendered exactly once");
                }
                console.log("test successful");
            })().catch((e) => console.error(e.message || e));
        """, login="admin", timeout=60)
