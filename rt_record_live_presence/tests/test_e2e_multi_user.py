import logging
import threading
import time

import requests

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import HOST, TEST_CURSOR_COOKIE_NAME

READY_SIGNAL = "presence-e2e:alice-ready"
TIMEOUT = 40  # seconds, for each step of the scenario


class _SignalHandler(logging.Handler):
    """Turn a console.log() of the browser into a ``threading.Event``."""

    def __init__(self, signal, event):
        super().__init__(logging.INFO)
        self.signal = signal
        self.event = event

    def emit(self, record):
        # Only the browser console: the test code itself is logged too, and
        # it contains the signal.
        if record.name.endswith(".browser") and record.getMessage() == self.signal:
            self.event.set()


@tagged("post_install", "-at_install")
class TestRecordPresenceE2E(HttpCase):
    """Two agents open the same ticket at the same time.

    * Alice works in a real (headless) Chrome.
    * Bob is a second, independent HTTP client with his own session, talking
      to the same JSON-RPC routes as the web client does.

    Every step must travel through the server and the websocket bus: nothing
    is faked on either side, and the heartbeat interval is far longer than
    the test, so a step can only succeed through a real-time push.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = "base.group_user,base.group_partner_manager"
        cls.alice = new_test_user(cls.env, login="presence_alice", name="Alice Agent", groups=groups)
        cls.bob = new_test_user(cls.env, login="presence_bob", name="Bob Agent", groups=groups)
        cls.ticket = cls.env["res.partner"].create({"name": "Ticket 1042: printer offline"})
        cls.env["record.presence.model"].with_context(active_test=False).search([]).unlink()
        cls.env["record.presence.model"].create({
            "model_id": cls.env["ir.model"]._get_id("res.partner"),
            "show_editing": True,
        })
        cls.env["ir.config_parameter"].sudo().set_int("record_presence.heartbeat_interval", 600)

    def _bob_client(self, bob_sid, alice_ready, stop, errors):
        """Bob's browser tab, driven step by step from the server's point of view."""
        http = requests.Session()
        http.cookies.set("session_id", bob_sid, domain=HOST)
        key = f"res.partner,{self.ticket.id}"
        tab_id = "bob-tab"
        state = {"editing": False}

        def call(route, **params):
            # the test cursor key changes for every browser_js run: read it late
            http.cookies.set(TEST_CURSOR_COOKIE_NAME, self.http_request_key, domain=HOST)
            response = http.post(
                f"{self.base_url()}{route}",
                json={"jsonrpc": "2.0", "method": "call", "id": 0, "params": params},
                timeout=15,
            )
            response.raise_for_status()
            payload = response.json()
            if "error" in payload:
                raise AssertionError(f"{route} failed: {payload['error']}")
            return payload["result"]

        def alice_in(viewers):
            return next((v for v in viewers if v["user_id"] == self.alice.id), None)

        def wait_for_alice(predicate, label):
            deadline = time.monotonic() + TIMEOUT
            while time.monotonic() < deadline:
                if stop.is_set():
                    raise AssertionError(f"stopped while waiting for: {label}")
                result = call(
                    "/record_presence/heartbeat",
                    tab_id=tab_id,
                    records=[["res.partner", self.ticket.id, state["editing"]]],
                )
                if predicate(alice_in(result.get(key, []))):
                    return
                time.sleep(0.25)
            raise AssertionError(f"Bob timed out waiting for: {label}")

        try:
            if not alice_ready.wait(TIMEOUT):
                raise AssertionError("Alice never opened the ticket")
            # 1. Bob opens the ticket Alice is already looking at.
            viewers = call(
                "/record_presence/join",
                res_model="res.partner", res_id=self.ticket.id, tab_id=tab_id, is_editing=False,
            )
            if not alice_in(viewers):
                raise AssertionError(f"Bob should see Alice on the ticket, got {viewers}")
            # 2. Alice starts typing: Bob must learn it from the server.
            wait_for_alice(lambda alice: alice and alice["is_editing"], "Alice editing")
            # 3. Bob starts editing too: Alice's browser must show it.
            state["editing"] = True
            call(
                "/record_presence/editing",
                res_model="res.partner", res_id=self.ticket.id, tab_id=tab_id, is_editing=True,
            )
            # 4. Alice backs off and discards her changes.
            wait_for_alice(lambda alice: alice and not alice["is_editing"], "Alice discarded")
            # 5. Bob closes the ticket.
            call("/record_presence/leave", tab_id=tab_id, records=[["res.partner", self.ticket.id]])
        except Exception as e:  # noqa: BLE001 - reported by the main thread
            errors.append(e)

    def test_two_agents_on_the_same_ticket(self):
        bob_session = self.authenticate("presence_bob", "presence_bob")
        # keep Bob's session alive: browser_js() deletes the current one
        self.session = None

        alice_ready, stop, errors = threading.Event(), threading.Event(), []
        handler = _SignalHandler(READY_SIGNAL, alice_ready)
        test_logger = logging.getLogger(__name__)
        previous_level = test_logger.level
        test_logger.setLevel(logging.INFO)
        test_logger.addHandler(handler)
        bob = threading.Thread(
            target=self._bob_client,
            args=(bob_session.sid, alice_ready, stop, errors),
            name="presence-e2e-bob",
            daemon=True,
        )
        bob.start()

        code = """
        (async () => {
            const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
            const waitFor = async (check, label) => {
                const start = Date.now();
                while (Date.now() - start < TIMEOUT_MS) {
                    const result = check();
                    if (result) {
                        return result;
                    }
                    await sleep(100);
                }
                throw new Error("Alice timed out waiting for: " + label);
            };
            const avatarOf = (name) =>
                [...document.querySelectorAll(".o_record_presence_avatar")].find((el) =>
                    (el.dataset.tooltip || "").includes(name)
                );

            // Alice opens the ticket and is alone on it.
            const input = await waitFor(
                () => document.querySelector(".o_field_widget[name=name] input, .o_field_widget[name=name] textarea"),
                "ticket form"
            );
            await waitFor(
                () => performance.getEntriesByType("resource").some((e) => e.name.endsWith("/record_presence/join")),
                "join request"
            );
            await sleep(1000); // let the websocket subscription reach the server
            if (document.querySelector(".o_record_presence_avatar")) {
                throw new Error("nobody else should be on the ticket yet");
            }
            console.log("READY_SIGNAL");

            // 1. Bob opens the same ticket: his avatar is pushed to Alice.
            const bob = await waitFor(() => avatarOf("Bob Agent"), "Bob's avatar");
            if (bob.classList.contains("o_record_presence_editing")) {
                throw new Error("Bob is only viewing");
            }
            if (!bob.dataset.tooltip.includes("viewing")) {
                throw new Error("bad tooltip: " + bob.dataset.tooltip);
            }

            // 2. Alice starts typing (Bob checks that he sees it).
            input.value = "Ticket 1042: printer offline (Alice on it)";
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.dispatchEvent(new Event("change", { bubbles: true }));

            // 3. Bob starts editing: Alice gets the pencil badge, live.
            await waitFor(() => {
                const avatar = avatarOf("Bob Agent");
                return (
                    avatar &&
                    avatar.classList.contains("o_record_presence_editing") &&
                    avatar.querySelector(".o_record_presence_badge") &&
                    avatar.dataset.tooltip.includes("editing")
                );
            }, "Bob's editing badge");

            // 4. Alice sees the warning and discards her changes.
            document.querySelector(".o_form_button_cancel").click();

            // 5. Bob closes the ticket: his avatar disappears.
            await waitFor(() => !document.querySelector(".o_record_presence_avatar"), "Bob leaving");
            if (document.querySelector(".o_notification")) {
                throw new Error("presence must never show a notification");
            }
            console.log("test successful");
        })().catch((e) => console.error(e.message || e));
        """
        code = code.replace("READY_SIGNAL", READY_SIGNAL).replace("TIMEOUT_MS", str(TIMEOUT * 1000))
        try:
            self.browser_js(
                f"/odoo/res.partner/{self.ticket.id}", code,
                login="presence_alice", timeout=TIMEOUT * 4,
            )
        finally:
            stop.set()
            bob.join(TIMEOUT)
            test_logger.removeHandler(handler)
            test_logger.setLevel(previous_level)
        self.assertFalse(bob.is_alive(), "Bob's client did not finish")
        if errors:
            raise errors[0]
        self.assertFalse(
            self.env["record.presence"].search_count([
                ("res_model", "=", "res.partner"),
                ("res_id", "=", self.ticket.id),
                ("user_id", "=", self.bob.id),
            ]),
            "Bob left the ticket: his viewer row is gone",
        )
