'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { telemetry } = require('./telemetry.cjs');

const SERVICE_NAMES = [
  'safenestt-commander-ui.service',
  'safenestt-commander-mcp.service',
  'desktop-commander-remote.service',
];

function activity() {
  const snapshot = telemetry();
  const alerts = [];
  const services = [];
  const warn = (type, message) => alerts.push({ type, message });

  const memoryRatio = Number(snapshot.freeGiB) / Number(snapshot.totalGiB);
  if (Number.isFinite(memoryRatio) && memoryRatio < 0.15) {
    warn('warning', 'Available memory is below 15%');
  }
  const diskRatio = snapshot.disk.availableGiB / snapshot.disk.totalGiB;
  if (Number.isFinite(diskRatio) && diskRatio < 0.15) {
    warn('warning', 'Available disk space is below 15%');
  }
  if (snapshot.load[0] > snapshot.cpus) {
    warn('warning', 'One-minute system load exceeds the logical CPU count');
  }

  for (const name of SERVICE_NAMES) {
    let status = 'unknown';
    try {
      status = execFileSync('/usr/bin/systemctl', ['--user', 'is-active', name], {
        encoding: 'utf8',
        timeout: 1500,
        stdio: ['ignore', 'pipe', 'ignore'],
      }).trim();
    } catch (error) {
      status = String(error.stdout || 'inactive').trim() || 'inactive';
    }
    services.push({ name, status });
    if (status !== 'active') warn('warning', name + ' is ' + status);
  }

  const auditPath = path.join(__dirname, 'usage-audit.jsonl');
  let events = [];
  try {
    events = fs.readFileSync(auditPath, 'utf8')
      .trim()
      .split('\n')
      .filter(Boolean)
      .slice(-50)
      .flatMap((line) => {
        try {
          const event = JSON.parse(line);
          return [{ time: event.time, event: event.event }];
        } catch {
          return [];
        }
      })
      .reverse();
  } catch {
    warn('warning', 'Dashboard activity log is unavailable');
  }

  return {
    observedAt: snapshot.observedAt,
    alerts,
    services,
    events,
    scope: 'Dashboard startup events and current resource checks only; this is not a complete MCP, terminal, desktop, or file-operation audit',
  };
}

module.exports = { activity, SERVICE_NAMES };
