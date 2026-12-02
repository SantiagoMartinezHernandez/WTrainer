# Assemble both editor tabs into the single flow file that Node-RED loads.
FROM nodered/node-red:5.0.9 AS flows
COPY exercise_app/interface/flows.json exercise_app/interface/join_flows.js /tmp/
COPY trainerbot_rehab/dashboard/flows.json /tmp/robot-tools.json
RUN node /tmp/join_flows.js /tmp/flows.json /tmp/robot-tools.json /tmp/dashboard.json

FROM nodered/node-red:5.0.9
# These packages supply the dashboard widgets, ROS connection, and PDF writer's drawing tools.
RUN npm install --no-audit --no-fund @flowfuse/node-red-dashboard@1.34.1 node-red-contrib-ros2-suite@0.2.0 pdf-lib@1.17.1
ENV NODE_PATH=/usr/src/node-red/node_modules
COPY --from=flows --chown=node-red:node-red /tmp/dashboard.json /data/flows.json
COPY exercise_app/interface/settings.js /opt/exercise_app/interface/settings.js
COPY exercise_app/reports/exercise_report.js /opt/exercise_app/reports/exercise_report.js
CMD ["--settings", "/opt/exercise_app/interface/settings.js"]
