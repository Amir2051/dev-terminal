'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { activity, SERVICE_NAMES } = require('./activity.cjs');

const html = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8');

test('Commander dashboard includes the supported navigation surfaces', () => {
  for (const label of ['Overview', 'Devices', 'Terminal', 'Files', 'Desktop', 'Processes', 'Activity & Alerts', 'Audit logs', 'Settings']) {
    assert.ok(html.includes(label), 'missing page label: ' + label);
  }
});

test('remote action surfaces remain explicitly disabled until a gateway is implemented', () => {
  assert.match(html, /Remote command execution is not currently exposed/);
  assert.match(html, /File listing, upload, download, and editing are not currently exposed/);
  assert.match(html, /Screen streaming and keyboard\/mouse control are not currently exposed/);
  assert.match(html, /not enabled/i);
});

test('activity monitor tracks the real Commander and desktop agent service names', () => {
  assert.deepEqual(SERVICE_NAMES, [
    'safenestt-commander-ui.service',
    'safenestt-commander-mcp.service',
    'desktop-commander-remote.service',
  ]);
  for (const service of SERVICE_NAMES) assert.ok(html.includes(service));
  assert.ok(html.includes('Service monitor update pending'));
});

test('activity snapshot has a stable, explicitly scoped response shape', () => {
  const result = activity();
  assert.equal(typeof result.observedAt, 'string');
  assert.ok(Array.isArray(result.alerts));
  assert.ok(Array.isArray(result.services));
  assert.ok(Array.isArray(result.events));
  assert.deepEqual(result.services.map((item) => item.name), SERVICE_NAMES);
  assert.match(result.scope, /not a complete MCP/);
});
