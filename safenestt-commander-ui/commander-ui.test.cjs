'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8');
const live = require('./telemetry.cjs');
const { activity, IMPORTANT_SERVICES } = require('./activity.cjs');

test('dashboard exposes the expanded live operations navigation', () => {
  for (const label of ['Overview', 'Devices', 'Services', 'Containers', 'Processes', 'Network', 'Storage', 'Activity & Alerts', 'Sensors', 'Terminal', 'Files', 'Desktop']) {
    assert.ok(html.includes('"' + label + '"') || html.includes('>' + label + '<') || html.includes('[' + label), 'missing page: ' + label);
  }
});

test('remote terminal, file, and desktop actions remain gated until secure gateways exist', () => {
  assert.match(html, /Authenticated command execution is not integrated/);
  assert.match(html, /device-scoped file broker is required/);
  assert.match(html, /verified session broker and approval are required/);
  assert.doesNotMatch(html, /fetch\(['"]\/api\/(terminal|files|desktop)/);
});

test('live data API functions return structured host snapshots', () => {
  const host = live.telemetry();
  assert.equal(typeof host.hostname, 'string');
  assert.ok(host.cpus > 0);
  assert.ok(host.memory.totalBytes > 0);
  assert.ok(Array.isArray(host.interfaces));
  assert.equal(typeof host.observedAt, 'string');
  assert.ok(Array.isArray(live.processes()));
  assert.ok(Array.isArray(live.services()));
  assert.ok(Array.isArray(live.storage()));
  assert.ok(Array.isArray(live.network().interfaces));
  assert.ok(Array.isArray(live.containers().containers));
  assert.ok(Array.isArray(live.sensors().readings));
});

test('activity monitor checks the real UI tunnel and core SafeNestT services', () => {
  assert.deepEqual(IMPORTANT_SERVICES, [
    'safenestt-commander-ui.service',
    'safenestt-commander-mcp.service',
    'cloudflared-commander.service',
    'desktop-commander-remote.service',
    'hermes-engine.service',
    'safenestt-backend.service',
    'safenestt-engine.service',
  ]);
  const result = activity();
  assert.ok(Array.isArray(result.alerts));
  assert.ok(Array.isArray(result.services));
  assert.ok(Array.isArray(result.events));
  assert.equal(result.services.length, IMPORTANT_SERVICES.length);
  assert.match(result.scope, /selected systemd services/);
});

test('dashboard polls all live data feeds and displays feed degradation', () => {
  for (const route of ['/api/status', '/api/processes', '/api/activity', '/api/services', '/api/containers', '/api/network', '/api/storage', '/api/sensors']) {
    assert.ok(html.includes(route), 'missing live feed: ' + route);
  }
  assert.match(html, /setInterval\(refresh,5000\)/);
  assert.match(html, /feeds degraded/);
});
