// The lab and home dashboards can each use their own local SSH tunnel.
process.env.TRAINERBOT_ROS_PORT ||= "9090";

module.exports = {
    uiHost: "127.0.0.1",
    uiPort: 1880,
    flowFilePretty: true,
    functionGlobalContext: {
        // Register the laptop's report writer under the name "saveExerciseSession".
        // In the editor, "Save session and report" calls it with the record from the Pi.
        saveExerciseSession: require("../reports/exercise_report")
    }
};
