// Run with Node.js and the dashboard image's pdf-lib dependency (no ROS or robot needed).
const test = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { PDFDocument } = require("pdf-lib");
const main = require("../interface/flows.json");
const santi = require("../../trainerbot_rehab/dashboard/flows.json");
const joinFlows = require("../interface/join_flows");
const flow = joinFlows(main, santi);
const save = require("../reports/exercise_report.js");

const byId = new Map(flow.map(n => [n.id, n]));
const exercises = [
    { id: "pull_up", name: "Pull-ups", thresholds: { extended_degrees: 150, bent_degrees: 90, both_elbows_required: true } },
    { id: "dip", name: "Dips", thresholds: { extended_degrees: 150, bent_degrees: 90, tracked_elbows: "either" } },
    { id: "core_reach", name: "Seated Forward Lean", thresholds: { upright_hip_degrees: 85, flexed_hip_degrees: 65 } },
    { id: "core_reach", name: "Seated Forward Lean", thresholds: { lean_degrees: 20, return_degrees: 5 } } // Earlier recording.
];

// Run the Function node's actual editor code with a message from the test.
const code = id => new Function("msg", byId.get(id).func);

test("two independent tabs share one dashboard and ROS bridge", () => {
    assert.equal(byId.size, flow.length);
    const connections = flow.filter(n => n.type === "ros2-connection");
    assert.equal(connections.length, 1);
    assert.equal(flow.filter(n => n.type === "ui-base").length, 1);
    for (const [nodes, route] of [[main, "/page1"], [santi, "/santi"]]) {
        const page = nodes.find(n => n.type === "ui-page");
        assert.equal(page.path, route);
        assert.equal(nodes.filter(n => n.type === "tab").length, 1);
        const ownIds = new Set(nodes.map(n => n.id));
        for (const n of nodes) {
            if (n.type === "ui-group") assert.equal(n.page, page.id);
            if (n.group) assert.ok(ownIds.has(n.group));
            for (const id of (n.wires || []).flat()) assert.ok(ownIds.has(id), n.name);
            if (n.connection) assert.equal(n.connection, connections[0].id);
        }
    }

    function commands(nodes) {
        return nodes.filter(n => n.type === "ui-button" && n.payloadType === "json")
            .map(n => JSON.parse(n.payload).data).sort();
    }
    const exerciseButtons = main.filter(n => n.group === byId.get("choose-forward-lean").group);
    assert.deepEqual(commands(exerciseButtons), ["core_reach", "dip", "no_game", "pull_up"]);
    for (const button of exerciseButtons.filter(n => n.type === "ui-button")) {
        assert.deepEqual(button.wires, [["0687a04eb3ee1f5b", "elbow-show-frame"]]);
    }
    assert.deepEqual(commands(santi), ["seated_core_lean", "left_elbow_flexion", "more_details", "no_game",
        "right_elbow_flexion", "shoulder_abduction", "start_follower", "stop_follower", "suggest_routine"]
        .sort());
    assert.ok(santi.some(n => n.type === "ui-switch"));
    const drivePad = byId.get("chassis-drive-pad");
    const speeds = drivePad.wires[0][0];
    assert.ok(byId.get(speeds).wires[0].includes("manual-drive-pub"));
    for (const [direction, linear, turn] of [
        ["forward", 0.10, 0], ["reverse", -0.10, 0], ["left", 0, 0.45],
        ["right", 0, -0.45], ["stop", 0, 0]
    ]) {
        const twist = code(speeds)({payload: direction}).payload;
        assert.equal(twist.linear.x, linear);
        assert.equal(twist.angular.z, turn);
    }
    assert.throws(() => joinFlows(flow, santi), /current flow/);
});

test("holding a drive button refreshes motion only while the browser has control", () => {
    const window = new EventTarget();
    const document = new EventTarget();
    const socket = new (require("node:events").EventEmitter)();
    socket.connected = true;
    const sent = [];
    let tick;
    const source = byId.get("chassis-drive-pad").format;
    assert.match(source, /@pointercancel="releasePointer"/);
    assert.match(source, /@lostpointercapture="releasePointer"/);
    const script = source.match(/<script>([\s\S]*?)<\/script>/)[1].replace("export default", "");
    const component = require("node:vm").runInNewContext("(" + script + ")", {
        window, document, setInterval(fn) { tick = fn; return 1; }, clearInterval() { tick = null; }
    });
    const pad = { ...component.data(), $socket: socket, send(msg) { sent.push(msg.payload); } };
    for (const [name, fn] of Object.entries(component.methods)) pad[name] = fn.bind(pad);
    component.mounted.call(pad);
    const pointer = { button: 0, isPrimary: true, pointerId: 4, currentTarget: { setPointerCapture() {} } };
    pad.pressPointer(pointer, "forward");
    tick();
    pad.releasePointer(pointer);
    assert.deepEqual(sent, ["forward", "forward", "stop"]);
    assert.equal(tick, null);

    for (const interrupt of [() => window.dispatchEvent(new Event("blur")), () => {
        document.hidden = true;
        document.dispatchEvent(new Event("visibilitychange"));
    }]) {
        pad.pressPointer(pointer, "left");
        interrupt();
        assert.equal(sent.at(-1), "stop");
        assert.equal(tick, null);
        document.hidden = false;
    }
    const key = { key: " ", preventDefault() {} };
    pad.pressKey(key, "reverse");
    pad.releaseKey(key, "reverse");
    assert.deepEqual(sent.slice(-2), ["reverse", "stop"]);
    pad.pressPointer(pointer, "right");
    socket.connected = false;
    socket.emit("disconnect");
    assert.equal(tick, null);
    const count = sent.length;
    pad.pressPointer(pointer, "right");
    socket.connected = true;
    pad.releasePointer(pointer);
    assert.equal(sent.length, count);
    component.beforeUnmount.call(pad);
});

test("Advanced Functionalities uses Santi's command, microphone and coach topics", () => {
    const group = byId.get("other-functionalities");
    assert.equal(group.name, "Advanced Functionalities");
    assert.equal(byId.get(group.page).path, "/page1");
    const requests = {
        "other-start-framing": "start_follower",
        "other-pause-framing": "stop_follower",
        "other-routine": "suggest_routine",
        "other-details": "more_details"
    };
    for (const [id, command] of Object.entries(requests)) {
        const button = byId.get(id);
        assert.equal(button.group, group.id);
        assert.deepEqual(JSON.parse(button.payload), { data: command });
        const [output] = button.wires;
        assert.equal(output.length, 1);
        const publisher = byId.get(output[0]);
        assert.equal(publisher.topic, "/trainerbot/selected_game");
        assert.equal(publisher.rosType, "std_msgs/msg/String");
    }

    const mic = byId.get("other-voice");
    assert.equal(mic.group, group.id);
    assert.equal(mic.onvalueType, "bool");
    assert.equal(mic.offvalueType, "bool");
    assert.equal(mic.passthru, false); // A switch update from ROS must not republish itself.
    assert.deepEqual(mic.wires, [["other-wrap-mic"]]);
    for (const active of [true, false]) {
        assert.deepEqual(code("other-wrap-mic")({ payload: active }).payload, { data: active });
    }
    assert.deepEqual(byId.get("other-wrap-mic").wires, [["other-mic-pub"]]);
    for (const id of ["other-mic-pub", "other-mic-sub"]) {
        assert.equal(byId.get(id).topic, "/trainerbot/mic_active");
        assert.equal(byId.get(id).rosType, "std_msgs/msg/Bool");
    }
    assert.deepEqual(byId.get("other-mic-sub").wires, [["other-read-mic"]]);
    assert.equal(byId.get("other-read-mic").rules[0].to, "payload.data");
    assert.deepEqual(byId.get("other-read-mic").wires, [[mic.id]]);

    const aiVoice = byId.get("other-ai-voice");
    assert.equal(aiVoice.group, group.id);
    assert.match(aiVoice.format, /Gemini Live/);
    assert.match(aiVoice.format, /AI Speaking/);
    assert.equal(byId.get("other-gemini-sub").topic, "/trainerbot/gemini_online");
    assert.equal(byId.get("other-transcript-sub").topic, "/trainerbot/user_transcript");
    assert.equal(byId.get("other-ai-state-sub").topic, "/trainerbot/ai_state");
    assert.deepEqual(byId.get("other-ai-status-fn").wires, [[aiVoice.id]]);
    const reply = byId.get("other-response");
    assert.equal(reply.group, group.id);
    assert.equal(byId.get("other-coach-sub").topic, "/trainerbot/coach_message");
    assert.deepEqual(byId.get("other-coach-sub").wires, [[reply.id]]);
    assert.match(reply.format, /\{\{[^}]*msg\?\.payload\?\.data/);
});

test("Page 1 shows live records and saves reports only for finished sets", async () => {
    const rosInputs = main.filter(n => n.type === "ros2-subscribe").map(n => n.topic).sort();
    assert.deepEqual(rosInputs, ["/trainerbot/ai_state", "/trainerbot/coach_message",
        "/trainerbot/exercises/preview", "/trainerbot/exercises/session",
        "/trainerbot/gemini_online", "/trainerbot/mic_active", "/trainerbot/user_transcript"]);
    assert.equal(byId.get("0687a04eb3ee1f5b").topic, "/trainerbot/selected_game");
    assert.equal(byId.get("manual-drive-pub").topic, "/trainerbot/base_drive");
    const screen = new Map();
    // Each Function node has a private context, and shares the tab's flow context.
    function widget(id) {
        const run = new Function("msg", "context", "flow", byId.get(id).func);
        const context = new Map();
        return msg => run(msg, context, screen);
    }
    const camera = widget("elbow-show-frame");
    const followerLink = byId.get("santi-framing-preview-out");
    assert.ok(byId.get("santi-elbow-camera-sub").wires[0].includes(followerLink.id));
    assert.deepEqual(followerLink.links, ["framing-preview-in"]);
    assert.deepEqual(byId.get("framing-preview-in").wires, [["elbow-show-frame"]]);
    const follower = (active, exercise = null, image = "framing-jpeg") => ({
        topic: "/trainerbot/elbow_preview",
        payload: { data: JSON.stringify({ exercise_id: exercise, follow_active: active,
            image, status: "Tracking" }) }
    });
    assert.deepEqual(camera(follower(false)), [{ payload: { image: "framing-jpeg", status: "Live Camera · Tracking" } }, null]);
    assert.deepEqual(camera(follower(true)), [{ payload: { image: "framing-jpeg", status: "Auto Framing · Tracking" } }, null]);
    assert.equal(camera(follower(true, "shoulder_abduction")), null);
    assert.equal(camera(follower(false, null, "") )[0].reset, true);
    const sample = { image: "jpeg", status: "Tracking", exercise_id: "dip", angle_degrees: 80.37333535678283 };
    const message = value => ({ payload: { data: JSON.stringify(value) } });
    const [image, angle] = camera(message(sample));
    assert.deepEqual(image.payload, sample);
    assert.equal(angle.payload, 80);
    assert.equal(camera(message({ ...sample, angle_degrees: 89.8 }))[1].payload, 90);
    assert.equal(image.reset, undefined);
    assert.equal(camera(message({ exercise_id: "dip", status: "Waiting for the robot camera." }))[0].reset, undefined);
    assert.equal(camera(message({ ...sample, angle_degrees: null }))[1], null);
    const [idle, idleAngle] = camera(message({ status: "Set ended" }));
    assert.equal(idle.reset, true);
    assert.equal(idleAngle, null);
    const timeout = byId.get("elbow-frame-timeout");
    assert.deepEqual(timeout.wires, [["elbow-camera-view"]]);
    assert.match(JSON.parse(timeout.op2).status, /5 seconds/);

    const session = widget("exercise-decode-session");
    assert.deepEqual(byId.get("exercise-decode-session").wires,
        [["exercise-score-widget"], ["exercise-save-session"], ["elbow-show-frame"]]);
    assert.match(byId.get("exercise-guide-panel").format, /sit sideways/i);
    const [, leanAngle] = camera(message({ ...sample, exercise_id: "core_reach", angle_degrees: 63.7 }));
    assert.equal(leanAngle.payload, 64);
    assert.match(byId.get("exercise-score-widget").format, /counting_rule\.upright_hip_degrees/);
    assert.match(byId.get("exercise-score-widget").format, /counting_rule\.flexed_hip_degrees/);
    assert.match(byId.get("exercise-score-widget").format, /counting_rule\.lean_degrees/);

    const active = { exercise: "dip", exercise_name: "Dips", session_id: "first", status: "active",
        rep_count: 0, started_at: "2026-12-01T12:00:00+00:00" };
    const finished = { ...active, status: "finished", rep_count: 5 };
    const AsyncFunction = (async () => {}).constructor;
    const runSave = new AsyncFunction("msg", "context", "flow", "global", "node", byId.get("exercise-save-session").func);
    const saveContext = new Map();
    const saveNode = (msg, writer, node) => runSave(msg, saveContext, screen, writer, node);
    const [score, activeForReport, reset] = session(message(active));
    assert.equal(camera(follower(true)), null); // A late follower image cannot replace a set.
    assert.equal(score.payload.rep_count, 0);
    assert.deepEqual(await saveNode(activeForReport), { payload: "" });
    assert.equal(camera(reset)[1].class, "exercise-angle-empty");
    assert.equal(camera(message(sample))[1].class, "exercise-angle-live");
    const [finalScore, forReport, endReset] = session(message(finished));
    assert.equal(finalScore.payload.rep_count, 5);
    const [clearedCamera, clearedGauge] = camera(endReset);
    assert.equal(clearedCamera.reset, true); // Cancel the active-camera timeout.
    assert.equal(clearedCamera.payload.image, undefined);
    assert.equal(clearedGauge.class, "exercise-angle-empty");
    assert.equal(session(message(active)), null);   // Replayed zero after the final five.
    const [replayedScore, replayedReport] = session(message(finished));
    assert.equal(replayedScore, null);
    assert.equal(replayedReport.payload.session_id, finished.session_id);
    assert.equal(camera(message(sample)), null);    // Late camera image after finishing.

    const reportWriter = { get: () => async set => set.session_id + ".pdf" };
    const failingWriter = { get: () => async () => { throw new Error("Disk full"); } };
    const failed = await saveNode(forReport, failingWriter, { error() {} });
    assert.equal(failed.payload, "Could not save the PDF.");
    const saved = await saveNode(replayedReport, reportWriter);
    assert.equal(saved.payload, "PDF saved in outputs/reports.");
    assert.equal(await saveNode(replayedReport, reportWriter), null);

    const older = { ...finished, started_at: "2026-12-01T11:00:00+00:00", session_id: "before-reconnect" };
    const [oldScore, oldReport] = session(message(older));
    assert.equal(oldScore, null);
    assert.ok(oldReport);
    const saving = saveNode(oldReport, reportWriter);
    const second = { ...active, session_id: "second", started_at: "2026-12-01T12:05:00+00:00" };
    session(message(second));
    assert.equal(await saving, null);   // An older set saved during the current session.
    assert.equal(session(message(active))[0], null);
    assert.equal(camera(message({ ...sample, session_id: "first" })), null);
    assert.equal(camera(message({ ...sample, session_id: "second" }))[1].payload, 80);

    // The Pi may start a set before its clock has synchronized on the lab network.
    const ordered = { ...active, node_run_id: "run-A", session_id: "after-reboot", set_number: 5,
        started_at: "2026-11-28T09:00:00Z" };
    const [orderedScore, orderedReport, firstFrame] = session(message(ordered));
    assert.equal(orderedScore.payload.session_id, ordered.session_id);
    assert.equal(orderedReport.payload.node_run_id, undefined);
    assert.equal(orderedReport.payload.set_number, undefined);
    assert.match(camera(firstFrame)[0].payload.status, /Waiting/);
    const next = { ...ordered, session_id: "after-clock-reset", set_number: 6, started_at: "2026-11-27T09:00:00Z" };
    assert.equal(session(message(next))[0].payload.session_id, next.session_id);
    assert.equal(camera(message({ ...sample, session_id: next.session_id }))[0].payload.image, "jpeg");
    const stale = { ...ordered, session_id: "unseen-set-4", set_number: 4 };
    assert.equal(session(message(stale))[0], null);
    assert.ok(session(message({ ...stale, status: "finished" }))[1]);  // An old PDF can still be saved.
    const reboot = { ...next, session_id: "first-after-restart", node_run_id: "run-B", set_number: 1 };
    session(message(reboot));
    assert.equal(camera(message({ ...sample, session_id: reboot.session_id }))[1].payload, 80);
    assert.equal(session(message({ ...ordered, session_id: "old-run", set_number: 7 }))[0], null);

    // A click after finishing immediately gives feedback even before the Pi responds.
    const [, , endFrame] = session(message({ ...reboot, status: "finished" }));
    camera(endFrame);
    assert.match(camera({ payload: { data: "dip" } })[0].payload.status, /Waiting for the robot camera/);
    assert.equal(camera(follower(true)), null); // Keep waiting for the exercise's own camera.
    assert.equal(camera(message({ status: "Choose an exercise to see your set." })), null);
    assert.equal(camera({ payload: { data: "no_game" } })[0].reset, true);
});

test("a finished set saves one JSON and one PDF, including after a repeated finish", async t => {
    const folder = await fs.mkdtemp(path.join(os.tmpdir(), "trainerbot-report-"));
    const previous = process.env.TRAINERBOT_REPORT_DIR;
    process.env.TRAINERBOT_REPORT_DIR = folder;
    t.after(async () => {
        if (previous === undefined) delete process.env.TRAINERBOT_REPORT_DIR;
        else process.env.TRAINERBOT_REPORT_DIR = previous;
        await fs.rm(folder, { recursive: true, force: true });
    });
    for (const e of exercises) {
        const active = {
            session_id: randomUUID(), exercise: e.id, status: "active", elapsed_seconds: 0,
            started_at: "2026-01-01T12:00:00Z", reps: [], rep_count: 0,
            counting_rule: e.thresholds
        };
        const ended = { ...active, status: "finished",
            ended_at: "2026-01-01T12:00:04Z", elapsed_seconds: 4, rep_count: 1,
            reps: [{ number: 1, elapsed_seconds: 3, duration_seconds: 2, interval_seconds: null, pause_seconds: null }] };
        if (e.id === "dip") { // Switching exercises can finish a set before the first rep.
            ended.reps = [];
            ended.rep_count = 0;
        }
        await assert.rejects(save({ ...ended, exercise: "seated_core_lean" }), /Invalid exercise session/);
        await assert.rejects(save({ ...ended, session_id: "../outside" }), /Invalid exercise session/);
        const [filename, replay] = await Promise.all([save(ended), save(ended)]);
        assert.equal(filename, ended.session_id + ".pdf");
        assert.equal(replay, filename);
        const jsonFile = path.join(folder, ended.session_id + ".json");
        assert.deepEqual(JSON.parse(await fs.readFile(jsonFile, "utf8")), ended);
        const pdf = await PDFDocument.load(await fs.readFile(path.join(folder, filename)));
        assert.equal(pdf.getTitle(), e.name + " | TrainerBot exercise report");
        assert.equal(pdf.getPageCount(), 1);
    }
    assert.equal((await fs.readdir(folder)).length, exercises.length * 2);
});
