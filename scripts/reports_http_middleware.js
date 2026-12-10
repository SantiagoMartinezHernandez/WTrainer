// Lightweight Express/Connect middleware for Node-RED to browse and download
// generated PDF and JSON exercise reports from any phone or laptop browser.
const fs = require("node:fs");
const path = require("node:path");

const SAFE_REPORT_NAME = /^[A-Za-z0-9._-]+\.(pdf|json)$/;

function escapeHtml(text) {
    return String(text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function resolveReportDir() {
    if (process.env.TRAINERBOT_REPORT_DIR) {
        return path.resolve(process.env.TRAINERBOT_REPORT_DIR);
    }
    return path.resolve(__dirname, "..", "outputs", "reports");
}

function listReports(reportDir) {
    if (!fs.existsSync(reportDir)) return [];
    const entries = fs.readdirSync(reportDir, { withFileTypes: true });
    const files = [];
    for (const entry of entries) {
        if (!entry.isFile() || !SAFE_REPORT_NAME.test(entry.name)) continue;
        const fullPath = path.join(reportDir, entry.name);
        const stat = fs.statSync(fullPath);
        let exercise = "";
        let repCount = null;
        if (entry.name.endsWith(".pdf")) {
            const jsonPath = fullPath.replace(/\.pdf$/, ".json");
            if (fs.existsSync(jsonPath)) {
                try {
                    const meta = JSON.parse(fs.readFileSync(jsonPath, "utf8"));
                    exercise = meta.exercise_name || meta.exercise || "";
                    repCount = typeof meta.rep_count === "number" ? meta.rep_count : null;
                } catch (_) {
                    // Ignore malformed metadata sidecars
                }
            }
        }
        files.push({
            name: entry.name,
            mtimeMs: stat.mtimeMs,
            mtimeIso: new Date(stat.mtimeMs).toISOString().replace("T", " ").slice(0, 19) + " UTC",
            sizeKb: Math.max(1, Math.round(stat.size / 1024)),
            isPdf: entry.name.endsWith(".pdf"),
            exercise,
            repCount,
        });
    }
    files.sort((a, b) => b.mtimeMs - a.mtimeMs);
    return files;
}

function renderReportsHtml(files) {
    const pdfs = files.filter(f => f.isPdf);
    const rows = pdfs.map(f => {
        const label = f.exercise
            ? `${escapeHtml(f.exercise)}${f.repCount !== null ? ` (${f.repCount} reps)` : ""}`
            : escapeHtml(f.name);
        const jsonName = f.name.replace(/\.pdf$/, ".json");
        const hasJson = files.some(x => x.name === jsonName);
        return `
        <tr>
            <td><strong>${label}</strong><br><small>${escapeHtml(f.name)}</small></td>
            <td>${escapeHtml(f.mtimeIso)}</td>
            <td>${f.sizeKb} KB</td>
            <td class="actions">
                <a class="btn" href="/reports/${encodeURIComponent(f.name)}" target="_blank" rel="noopener">View PDF</a>
                <a class="btn sec" href="/reports/${encodeURIComponent(f.name)}?download=1" download>Download</a>
                ${hasJson ? `<a class="btn sec" href="/reports/${encodeURIComponent(jsonName)}">JSON</a>` : ""}
            </td>
        </tr>`;
    }).join("\n");

    return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TrainerBot Exercise Reports</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; max-width: 820px; margin: 24px auto; padding: 0 16px; color: #162a33; background: #f7faf9; }
  h1 { margin: 0 0 8px; color: #02665c; font-size: 1.5rem; }
  .top { display: flex; flex-wrap: wrap; gap: 10px; margin: 14px 0 20px; }
  .btn { display: inline-block; padding: 8px 14px; border-radius: 6px; background: #02665c; color: #fff; text-decoration: none; font-weight: 600; font-size: 0.9rem; }
  .btn.sec { background: #e6efed; color: #162a33; }
  table { width: 100%; border-collapse: collapse; background: #fff; border-radius: 8px; overflow: hidden; box-shadow: 0 1px 4px rgba(0,0,0,.06); }
  th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid #e4eceb; font-size: 0.92rem; }
  th { background: #eef5f3; color: #24404a; }
  td.actions { white-space: nowrap; }
  small { color: #5b7078; }
</style>
</head>
<body>
  <h1>TrainerBot Exercise Reports</h1>
  <div class="top">
    <a class="btn" href="/dashboard/page1">Back to Dashboard</a>
    ${pdfs.length ? '<a class="btn" href="/reports/latest.pdf" download>Download Latest PDF</a>' : ""}
  </div>
  ${pdfs.length ? `<table><thead><tr><th>Session</th><th>Saved</th><th>Size</th><th>Files</th></tr></thead><tbody>${rows}</tbody></table>`
    : "<p>No PDF reports saved yet. Complete an exercise and press <strong>End session</strong> first.</p>"}
</body>
</html>`;
}

module.exports = function reportsHttpMiddleware(req, res, next) {
    if (req.method !== "GET" && req.method !== "HEAD") return next();
    const parsedUrl = new URL(req.originalUrl || req.url, "http://localhost");
    const pathname = parsedUrl.pathname;

    if (pathname === "/reports" || pathname === "/reports/") {
        const files = listReports(resolveReportDir());
        const html = renderReportsHtml(files);
        res.statusCode = 200;
        res.setHeader("Content-Type", "text/html; charset=utf-8");
        res.end(req.method === "HEAD" ? undefined : html);
        return;
    }

    if (!pathname.startsWith("/reports/")) return next();

    const reportDir = resolveReportDir();
    const rawName = decodeURIComponent(pathname.slice("/reports/".length));

    let targetName = rawName;
    if (rawName === "latest.pdf") {
        const latestPdf = listReports(reportDir).find(f => f.isPdf);
        if (!latestPdf) {
            res.statusCode = 404;
            res.setHeader("Content-Type", "text/plain; charset=utf-8");
            res.end("No PDF reports saved yet.");
            return;
        }
        targetName = latestPdf.name;
    }

    if (!SAFE_REPORT_NAME.test(targetName)) {
        res.statusCode = 400;
        res.setHeader("Content-Type", "text/plain; charset=utf-8");
        res.end("Invalid report filename.");
        return;
    }

    const fullPath = path.join(reportDir, targetName);
    if (!fullPath.startsWith(reportDir + path.sep) || !fs.existsSync(fullPath)) {
        res.statusCode = 404;
        res.setHeader("Content-Type", "text/plain; charset=utf-8");
        res.end("Report not found.");
        return;
    }

    res.statusCode = 200;
    if (targetName.endsWith(".pdf")) {
        const forceDownload = parsedUrl.searchParams.get("download") === "1";
        const disp = forceDownload ? "attachment" : "inline";
        res.setHeader("Content-Type", "application/pdf");
        res.setHeader("Content-Disposition", `${disp}; filename="${targetName}"`);
    } else {
        res.setHeader("Content-Type", "application/json; charset=utf-8");
    }
    if (req.method === "HEAD") {
        res.end();
        return;
    }
    fs.createReadStream(fullPath).pipe(res);
};
