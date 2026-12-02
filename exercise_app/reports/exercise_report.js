const fs = require("node:fs/promises");
const { existsSync } = require("node:fs");
const path = require("node:path");
const { PDFDocument, StandardFonts, rgb } = require("pdf-lib");

const exerciseNames = { pull_up: "Pull-ups", dip: "Dips", core_reach: "Seated Forward Lean" };
// Node-RED sends the finished set here. It already contains every rep.
// Save one report at a time, even if ROS replays the same finish message.
let previousSave = Promise.resolve();
module.exports = function saveExerciseSession(set) {
    const save = previousSave.then(() => writeReport(set));
    previousSave = save.catch(() => {}); // One failed save must still allow the next set to save.
    return save;
};

async function writeReport(set) {
    // The ID comes from a ROS message and becomes part of a filename.
    const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
    if (!uuid.test(set.session_id) || !Object.hasOwn(exerciseNames, set.exercise)
        || set.status !== "finished" || !Array.isArray(set.reps) || set.reps.length !== set.rep_count) {
        throw new Error("Invalid exercise session");
    }

    const reportsFolder = path.resolve(process.env.TRAINERBOT_REPORT_DIR || "/reports");
    await fs.mkdir(reportsFolder, { recursive: true });
    const jsonFile = path.join(reportsFolder, set.session_id + ".json");
    const pdfFilename = set.session_id + ".pdf";
    const pdfFile = path.join(reportsFolder, pdfFilename);
    if (existsSync(jsonFile) && existsSync(pdfFile)) return pdfFilename;

    const pdf = await createReportPdf(set);
    await writeCompleteFile(jsonFile, JSON.stringify(set, null, 2) + "\n");
    await writeCompleteFile(pdfFile, pdf);
    return pdfFilename;
}

// Readers only see the new file after its last byte is written.
async function writeCompleteFile(filePath, contents) {
    const temporaryFile = filePath + ".tmp";
    await fs.writeFile(temporaryFile, contents);
    await fs.rename(temporaryFile, filePath);
}

function formatSeconds(seconds) {
    return seconds === null ? "—" : seconds.toFixed(2);
}

function formatUtcTime(timestamp) {
    return new Date(timestamp).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

// ExerciseSet has already timed the movements. This function takes those
// recorded values, draws a summary and a row per rep, and returns the PDF bytes.
async function createReportPdf(setRecord) {
    const pdf = await PDFDocument.create();
    const regularFont = await pdf.embedFont(StandardFonts.Helvetica);
    const boldFont = await pdf.embedFont(StandardFonts.HelveticaBold);
    const exerciseName = exerciseNames[setRecord.exercise];
    const forwardLean = setRecord.exercise === "core_reach";
    const rule = setRecord.counting_rule;
    // Use the rule saved with this set. Older records used both elbows or the left elbow.
    let trackedElbows = rule?.both_elbows_required ? "both elbows" : "left elbow";
    if (rule?.tracked_elbows === "either") trackedElbows = "either elbow";
    pdf.setTitle(exerciseName + " | TrainerBot exercise report");
    pdf.setAuthor("TrainerBot");
    const textColor = rgb(0.07, 0.18, 0.23);
    const headingColor = rgb(0.01, 0.40, 0.36);
    const secondaryTextColor = rgb(0.25, 0.34, 0.38);
    const summaryBackground = rgb(0.91, 0.96, 0.94);
    const dividerColor = rgb(0.78, 0.85, 0.85);
    const repsPerPage = 16;
    // A zero-rep set still gets one page. Rep 17 starts a second page.
    const pageCount = Math.max(1, Math.ceil(setRecord.reps.length / repsPerPage));

    for (let pageIndex = 0; pageIndex < pageCount; pageIndex++) {
        const page = pdf.addPage([595, 842]); // A4 portrait.
        // PDF coordinates start at the bottom. Our layout measures down from the top.
        function drawText(value, x, top, size = 11, font = regularFont, color = textColor, alignment = "left") {
            if (alignment === "right") x -= font.widthOfTextAtSize(value, size);
            page.drawText(value, { x, y: page.getHeight() - top, size, font, color });
        }
        function drawDivider(top) {
            page.drawLine({ start: { x: 42, y: page.getHeight() - top }, end: { x: 553, y: page.getHeight() - top }, thickness: 0.65, color: dividerColor });
        }

        drawText("TRAINERBOT   /   EXERCISE REPORT", 42, 49, 10, boldFont, headingColor);
        drawText(exerciseName, 41, 99, 35, boldFont);
        const subtitle = forwardLean ? "Camera-counted forward leans" : `Camera-counted reps (${trackedElbows})`;
        drawText(subtitle, 43, 121, 12, regularFont, headingColor);
        drawText("Started   " + formatUtcTime(setRecord.started_at), 43, 141);
        drawText("Ended     " + formatUtcTime(setRecord.ended_at), 43, 156);

        page.drawRectangle({ x: 42, y: page.getHeight() - 237, width: 511, height: 68, color: summaryBackground });
        drawText("Successful reps", 58, 191, 10, boldFont, headingColor);
        drawText(String(setRecord.rep_count), 58, 222, 24, boldFont);
        drawText("Session duration", 302, 191, 10, boldFont, headingColor);
        drawText(formatSeconds(setRecord.elapsed_seconds) + " s", 302, 222, 24, boldFont);

        drawText("Rep timings", 42, 274, 19, boldFont);
        drawText("All times in seconds", 553, 274, 10, regularFont, secondaryTextColor, "right");
        const columnRightEdges = [74, 192, 297, 421, 547];
        // If rep 1 ends at 4 s and rep 2 runs from 7 to 9 s, the second row
        // shows 9 s since selection, 2 s for the rep, 5 s since the last finish,
        // and a 3 s gap before rep 2 began.
        const headers = ["Rep", "Completed at", "Rep time", "Since last finish", "Between reps"];
        for (const [columnIndex, label] of headers.entries()) {
            drawText(label, columnRightEdges[columnIndex], 305, 10, boldFont, headingColor, "right");
        }
        drawDivider(315);
        const firstRepIndex = pageIndex * repsPerPage;
        const pageReps = setRecord.reps.slice(firstRepIndex, firstRepIndex + repsPerPage);
        if (pageReps.length === 0) {
            drawText("No full repetitions were recorded during this session.", 42, 345, 12);
        }
        for (const [rowIndex, rep] of pageReps.entries()) {
            const rowTop = 334 + rowIndex * 22;
            const cellTexts = [String(rep.number), formatSeconds(rep.elapsed_seconds), formatSeconds(rep.duration_seconds),
                formatSeconds(rep.interval_seconds), formatSeconds(rep.pause_seconds)];
            for (const [columnIndex, cellText] of cellTexts.entries()) {
                const font = columnIndex === 0 ? boldFont : regularFont;
                drawText(cellText, columnRightEdges[columnIndex], rowTop, 11, font, textColor, "right");
            }
            drawDivider(rowTop + 7);
        }
        const notesTop = Math.max(388, 334 + pageReps.length * 22 + 11);
        drawText("How the camera counted", 42, notesTop, 12, boldFont);
        // Quote the thresholds that were in effect when this set was recorded.
        const thresholds = setRecord.counting_rule;
        if (forwardLean) {
            let ruleText = "One rep is a forward lean followed by a return to the starting posture.";
            if (thresholds?.upright_hip_degrees != null) {
                const upright = thresholds.upright_hip_degrees;
                ruleText = `Start with a hip angle of ${upright}° or more, lean to ${thresholds.flexed_hip_degrees}° or less, then return to ${upright}° or more.`;
            } else if (thresholds?.lean_degrees != null) {
                // Earlier versions scored the change from the first seated frame.
                ruleText = `Lean forward at least ${thresholds.lean_degrees}° from your start and return to within ${thresholds.return_degrees}°.`;
            }
            drawText(ruleText, 42, notesTop + 18, 10.5);
        } else {
            const ruleText = thresholds
                ? `Extend to at least ${thresholds.extended_degrees}°, bend to ${thresholds.bent_degrees}° or less, then return to extension.`
                : "One tracked cycle runs from extension through a bend and back to extension.";
            drawText(ruleText, 42, notesTop + 18, 10.5);
        }
        drawText("Rep time starts when you leave the starting position and ends when you return.", 42, notesTop + 38, 10.5);
        drawText("Between reps is the pause. Since last finish includes the pause and the next rep.", 42, notesTop + 53, 10.5);
        drawDivider(786);
        drawText("Session " + setRecord.session_id, 42, 807, 9, regularFont, secondaryTextColor);
        drawText((pageIndex + 1) + " / " + pageCount, 553, 807, 10, boldFont, headingColor, "right");
    }
    return pdf.save();
}
