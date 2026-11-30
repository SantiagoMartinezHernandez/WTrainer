// Node-RED runs one flow file. In Git, each editor tab has its own file.
const fs = require("node:fs");

function joinFlows(exercises, robotTools) {
    // A Node-RED wire points to a node ID. Keep those IDs when combining the tabs.
    const nodes = new Map();
    // Both exports can contain the same dashboard, theme and ROS connection.
    const sharedConfigTypes = ["ui-base", "ui-theme", "ros2-connection"];
    for (const flow of [exercises, robotTools]) {
        if (flow.filter(node => node.type === "tab").length !== 1) {
            throw new Error("Export the current flow for each tab separately.");
        }
        for (const node of flow) {
            // The editor includes global settings in both current-flow exports.
            if (node.type === "global-config") continue; // npm versions are in the Dockerfile.
            const existing = nodes.get(node.id);
            if (!existing) {
                nodes.set(node.id, node);
                continue;
            }
            // The exercise tab was added first. Keep its copy of a shared config.
            // Two ordinary nodes with the same ID would send wires to the wrong place.
            if (existing.type !== node.type || !sharedConfigTypes.includes(node.type)) {
                throw new Error("Duplicate dashboard node: " + node.id);
            }
        }
    }
    return Array.from(nodes.values());
}

if (require.main === module) {
    const [main, robot, output] = process.argv.slice(2);
    const read = file => JSON.parse(fs.readFileSync(file, "utf8"));
    fs.writeFileSync(output, JSON.stringify(joinFlows(read(main), read(robot)), null, 4));
}

module.exports = joinFlows;
