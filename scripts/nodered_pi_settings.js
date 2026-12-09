// Node-RED settings wrapper for running Assaf's merged 2-page dashboard directly
// on the Raspberry Pi and serving it to any phone or laptop on the local network.
const baseSettings = require("../exercise_app/interface/settings");
const reportsHttpMiddleware = require("./reports_http_middleware");

module.exports = {
    ...baseSettings,
    flowFile: "flows.json",
    httpNodeMiddleware: reportsHttpMiddleware,
    uiHost: process.env.TRAINERBOT_UI_HOST || "0.0.0.0",
    uiPort: Number(process.env.TRAINERBOT_UI_PORT || baseSettings.uiPort || 1880),
};
