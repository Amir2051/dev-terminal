'use strict';

const fs = require('node:fs');
const path = require('node:path');
const live = require('./telemetry.cjs');

const IMPORTANT_SERVICES = [
  'safenestt-commander-ui.service',
  'safenestt-commander-mcp.service',
  'cloudflared-commander.service',
  'desktop-commander-remote.service',
  'hermes-engine.service',
  'safenestt-backend.service',
  'safenestt-engine.service',
];

function activity() {
  const snapshot = live.telemetry();
  const allServices = live.services();
  const services = IMPORTANT_SERVICES.map(name => {
    const item = allServices.find(x => x.name === name);
    return { name, status: item?.active || 'not-found', scope: item?.scope || 'unknown' };
  });
  const alerts = [];
  const warn = (type, message) => alerts.push({ type, message });
  if (snapshot.memory.usedPercent >= 90) warn('critical', 'Memory usage is above 90%');
  else if (snapshot.memory.usedPercent >= 80) warn('warning', 'Memory usage is above 80%');
  if (snapshot.disk?.usedPercent >= 90) warn('critical', 'Root filesystem usage is above 90%');
  else if (snapshot.disk?.usedPercent >= 80) warn('warning', 'Root filesystem usage is above 80%');
  if (snapshot.load[0] > snapshot.cpus) warn('warning', 'One-minute load exceeds logical CPU count');
  for (const service of services) {
    if (service.status !== 'active') warn('warning', service.name + ' is ' + service.status);
  }
  const auditPath = path.join(__dirname, 'usage-audit.jsonl');
  let events = [];
  try {
    events = fs.readFileSync(auditPath, 'utf8').split('\n').filter(Boolean).slice(-50).flatMap(line => {
      try { const event = JSON.parse(line); return [{ time: event.time, event: event.event }]; } catch { return []; }
    }).reverse();
  } catch { warn('warning', 'Dashboard activity log is unavailable'); }
  return {
    observedAt: snapshot.observedAt, alerts, services, events,
    summary: { totalServices: allServices.length, runningServices: allServices.filter(x => x.active === 'active').length },
    scope: 'Live host resource checks, selected systemd services, and dashboard startup events. This is not a complete MCP or remote-action audit.',
  };
}

module.exports = { activity, IMPORTANT_SERVICES };
