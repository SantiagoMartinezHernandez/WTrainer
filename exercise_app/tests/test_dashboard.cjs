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
    { id: "dip", name: "Dips", thresholds: { extended_degrees: 150, bent_degrees: 90 } },
    { id: "core_reach", name: "Seated Forward Lean", thresholds: { lean_degrees: 20, return_degrees: 5 } }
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
        assert.deepEqual(button.wires, [["0687a04eb3ee1f5b"]]);
    }
    assert.deepEqual(commands(santi), ["seated_core_lean", "left_elbow_flexion", "more_details", "no_game",
        "right_elbow_flexion", "shoulder_abduction", "start_follower", "stop_follower", "suggest_routine"]
        .sort());
    assert.ok(santi.some(n => n.type === "ui-switch"));
    for (const name of ["Forward", "Reverse", "Left", "Right"]) {
        const button = main.find(n => n.name === name);
        assert.ok(button.enablePointerdown && button.enablePointerup);
        assert.equal(button.pointerupPayload, "stop");
    }
    assert.throws(() => joinFlows(flow, santi), /current flow/);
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
    assert.match(aiVoice.format, /\bdisabled\b/);
    assert.deepEqual(aiVoice.wires.flat(), []);
    const reply = byId.get("other-response");
    assert.equal(reply.group, group.id);
    assert.equal(byId.get("other-coach-sub").topic, "/trainerbot/coach_message");
    assert.deepEqual(byId.get("other-coach-sub").wires, [[reply.id]]);
    assert.match(reply.format, /\{\{[^}]*msg\?\.payload\?\.data/);
});

test("Page 1 shows live records and saves reports only for finished sets", async () => {
    const rosInputs = main.filter(n => n.type === "ros2-subscribe").map(n => n.topic).sort();
    assert.deepEqual(rosInputs, ["/trainerbot/coach_message", "/trainerbot/exercises/preview",
        "/trainerbot/exercises/session", "/trainerbot/mic_active"]);
    assert.equal(byId.get("0687a04eb3ee1f5b").topic, "/trainerbot/selected_game");
    assert.equal(byId.get("manual-drive-pub").topic, "/trainerbot/manual_drive");
    const camera = code("elbow-show-frame");
    const sample = { image: "jpeg", status: "Tracking", exercise_id: "dip", angle_degrees: 81 };
    const message = value => ({ payload: { data: JSON.stringify(value) } });
    const [image, angle] = camera(message(sample));
    assert.deepEqual(image.payload, sample);
    assert.equal(angle.payload, 81);
    assert.equal(image.reset, undefined);
    assert.equal(camera(message({ exercise_id: "dip", status: "Waiting for the robot camera." }))[0].reset, undefined);
    assert.equal(camera(message({ ...sample, angle_degrees: null }))[1], null);
    const [idle, idleAngle] = camera(message({ status: "Set ended" }));
    assert.equal(idle.reset, true);
    assert.equal(idleAngle, null);
    const timeout = byId.get("elbow-frame-timeout");
    assert.deepEqual(timeout.wires, [["elbow-camera-view"]]);
    assert.match(JSON.parse(timeout.op2).status, /5 seconds/);

    const session = code("exercise-decode-session");
    assert.deepEqual(byId.get("exercise-decode-session").wires, [["exercise-score-widget", "exercise-save-session"]]);
    assert.match(byId.get("exercise-guide-panel").format, /left side facing the camera/);
    const [, leanAngle] = camera(message({ ...sample, exercise_id: "core_reach", angle_degrees: 20 }));
    assert.equal(leanAngle.payload, 20);
    assert.match(byId.get("exercise-score-widget").format, /counting_rule\.lean_degrees/);

    const active = { exercise: "dip", exercise_name: "Dips", session_id: "first", status: "active" };
    const finished = { ...active, status: "finished" };
    const AsyncFunction = (async () => {}).constructor;
    const saveNode = new AsyncFunction("msg", "global", "node", byId.get("exercise-save-session").func);
    // An active record has no writer available here. It must return before the file step.
    assert.equal(await saveNode(session(message(active))), null);
    const reportWriter = { get: () => async set => set.session_id + ".pdf" };
    const saved = await saveNode(session(message(finished)), reportWriter);
    assert.match(saved.payload, /Report saved for Dips in outputs\/reports\/first\.pdf/);
    const failingWriter = { get: () => async () => { throw new Error("Disk full"); } };
    const failed = await saveNode(session(message(finished)), failingWriter, { error() {} });
    assert.match(failed.payload, /Could not save Dips \(first\).*Disk full/);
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
