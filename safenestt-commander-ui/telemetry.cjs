'use strict';

const os = require('node:os');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');

let previousCpu = null;
let previousNetwork = null;
let previousNetworkAt = 0;

function command(file, args, timeout = 2500) {
  try {
    return execFileSync(file, args, { encoding: 'utf8', timeout, maxBuffer: 2 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'] }).trim();
  } catch {
    return null;
  }
}

function cpuCounters() {
  const line = fs.readFileSync('/proc/stat', 'utf8').split('\n')[0];
  const values = line.trim().split(/\s+/).slice(1).map(Number);
  return { idle: values[3] + (values[4] || 0), total: values.reduce((a, b) => a + b, 0) };
}

function cpuUsage() {
  try {
    const now = cpuCounters();
    const old = previousCpu;
    previousCpu = now;
    if (!old) return null;
    const total = now.total - old.total;
    const idle = now.idle - old.idle;
    return total > 0 ? Number(((1 - idle / total) * 100).toFixed(1)) : null;
  } catch { return null; }
}

function memory() {
  const values = {};
  for (const line of fs.readFileSync('/proc/meminfo', 'utf8').split('\n')) {
    const match = line.match(/^(\w+):\s+(\d+)/);
    if (match) values[match[1]] = Number(match[2]) * 1024;
  }
  const total = values.MemTotal || os.totalmem();
  const available = values.MemAvailable || os.freemem();
  return {
    totalBytes: total, availableBytes: available, usedBytes: total - available,
    totalGiB: Number((total / 2 ** 30).toFixed(1)),
    availableGiB: Number((available / 2 ** 30).toFixed(1)),
    usedPercent: Number(((1 - available / total) * 100).toFixed(1)),
    swapTotalBytes: values.SwapTotal || 0, swapFreeBytes: values.SwapFree || 0,
  };
}

function networkCounters() {
  const rows = fs.readFileSync('/proc/net/dev', 'utf8').split('\n').slice(2);
  const result = {};
  for (const row of rows) {
    const match = row.trim().match(/^([^:]+):\s+(.+)$/);
    if (!match) continue;
    const values = match[2].trim().split(/\s+/).map(Number);
    result[match[1].trim()] = { rxBytes: values[0], rxPackets: values[1], rxErrors: values[2], txBytes: values[8], txPackets: values[9], txErrors: values[10] };
  }
  return result;
}

function network() {
  const now = Date.now();
  const counters = networkCounters();
  const interfaces = Object.entries(counters).filter(([name]) => name !== 'lo').map(([name, value]) => {
    const old = previousNetwork?.[name];
    const seconds = previousNetworkAt ? Math.max((now - previousNetworkAt) / 1000, 0.001) : 0;
    return {
      name, ...value,
      rxBytesPerSec: old && seconds ? Math.max(0, Math.round((value.rxBytes - old.rxBytes) / seconds)) : null,
      txBytesPerSec: old && seconds ? Math.max(0, Math.round((value.txBytes - old.txBytes) / seconds)) : null,
      active: (value.rxBytes + value.txBytes) > 0,
      addresses: (os.networkInterfaces()[name] || []).filter(x => !x.internal).map(x => ({ address: x.address, family: x.family, cidr: x.cidr })),
    };
  });
  previousNetwork = counters;
  previousNetworkAt = now;
  const sockets = command('/usr/bin/ss', ['-s']);
  return { interfaces, socketSummary: sockets || 'Unavailable', observedAt: new Date().toISOString() };
}

function storage() {
  const output = command('/usr/bin/df', ['-P', '-B1', '-T']);
  if (!output) return [];
  return output.split('\n').slice(1).flatMap(line => {
    const parts = line.trim().split(/\s+/);
    if (parts.length < 7) return [];
    const [filesystem, type, total, used, available, percent, ...mount] = parts;
    return [{ filesystem, type, totalBytes: Number(total), usedBytes: Number(used), availableBytes: Number(available), usedPercent: Number.parseInt(percent, 10), mount: mount.join(' ') }];
  }).filter(x => x.totalBytes > 0 && !['tmpfs', 'devtmpfs', 'squashfs', 'overlay'].includes(x.type));
}

function processes() {
  const output = command('/usr/bin/ps', ['-eo', 'pid,ppid,pcpu,pmem,rss,stat,comm', '--sort=-pcpu'], 3000);
  if (!output) return [];
  return output.split('\n').slice(1, 61).flatMap(line => {
    const match = line.trim().match(/^(\d+)\s+(\d+)\s+([\d.]+)\s+([\d.]+)\s+(\d+)\s+(\S+)\s+(.+)$/);
    return match ? [{ pid: Number(match[1]), ppid: Number(match[2]), cpu: Number(match[3]), memory: Number(match[4]), rssMiB: Number((Number(match[5]) / 1024).toFixed(1)), state: match[6], name: match[7] }] : [];
  });
}

function services() {
  const collect = (scope, args) => {
    const output = command('/usr/bin/systemctl', args, 5000);
    if (!output) return [];
    return output.split('\n').flatMap(line => {
      const parts = line.trim().replace(/^●\s*/, '').split(/\s+/);
      if (parts.length < 4) return [];
      return [{ name: parts[0], load: parts[1], active: parts[2], sub: parts[3], description: parts.slice(4).join(' '), scope }];
    });
  };
  return [
    ...collect('user', ['--user', 'list-units', '--type=service', '--all', '--no-legend', '--no-pager']),
    ...collect('system', ['list-units', '--type=service', '--all', '--no-legend', '--no-pager']),
  ];
}

function containers() {
  const output = command('/usr/bin/docker', ['ps', '--all', '--no-trunc', '--format', '{{json .}}'], 5000);
  if (!output) return { available: false, containers: [], error: 'Docker CLI unavailable or daemon not responding' };
  const items = output.split('\n').filter(Boolean).flatMap(line => {
    try {
      const x = JSON.parse(line);
      return [{
        id: x.ID, name: x.Names, image: x.Image, state: x.State, status: x.Status,
        ports: x.Ports, createdAt: x.CreatedAt,
        health: /healthy/i.test(x.Status) ? 'healthy' : /unhealthy/i.test(x.Status) ? 'unhealthy' : /health: starting/i.test(x.Status) ? 'starting' : 'unknown',
      }];
    } catch { return []; }
  });
  const statsOutput = command('/usr/bin/docker', ['stats', '--no-stream', '--format', '{{json .}}'], 8000);
  const stats = new Map((statsOutput || '').split('\n').filter(Boolean).flatMap(line => {
    try { const x = JSON.parse(line); return [[x.Name, { cpuPercent: x.CPUPerc, memoryPercent: x.MemPerc, memoryUsage: x.MemUsage, networkIO: x.NetIO, blockIO: x.BlockIO, pids: x.PIDs }]]; } catch { return []; }
  }));
  for (const item of items) item.stats = stats.get(item.name) || null;
  return { available: true, containers: items, running: items.filter(x => x.state === 'running').length, stopped: items.filter(x => x.state !== 'running').length, observedAt: new Date().toISOString() };
}

function sensors() {
  const raw = command('/usr/bin/sensors', ['-j'], 3000);
  if (!raw) return { available: false, readings: [] };
  try {
    const data = JSON.parse(raw), readings = [];
    function walk(value, path = []) {
      if (!value || typeof value !== 'object') return;
      for (const [key, item] of Object.entries(value)) {
        if (typeof item === 'number' && /input|temp|fan|power/i.test(key)) readings.push({ source: path.join(' / '), metric: key, value: item });
        else if (item && typeof item === 'object') walk(item, [...path, key]);
      }
    }
    walk(data);
    return { available: true, readings: readings.slice(0, 40) };
  } catch { return { available: false, readings: [] }; }
}

function telemetry() {
  const disk = storage().find(x => x.mount === '/') || null;
  const mem = memory();
  const release = (() => { try { return fs.readFileSync('/etc/os-release', 'utf8').match(/^PRETTY_NAME="?([^"\n]+)"?/m)?.[1] || os.type(); } catch { return os.type(); } })();
  return {
    hostname: os.hostname(), platform: os.platform(), release, architecture: os.arch(),
    cpus: os.cpus().length, cpuUsagePercent: cpuUsage(), load: os.loadavg().map(x => Number(x.toFixed(2))),
    memory: mem, freeGiB: mem.availableGiB, totalGiB: mem.totalGiB,
    uptimeSeconds: Math.floor(os.uptime()), uptimeMinutes: Math.floor(os.uptime() / 60),
    disk: disk ? { totalGiB: Math.round(disk.totalBytes / 2 ** 30), availableGiB: Math.round(disk.availableBytes / 2 ** 30), usedPercent: disk.usedPercent } : null,
    interfaces: Object.entries(os.networkInterfaces()).filter(([name]) => name !== 'lo').map(([name, items]) => ({ name, active: items.some(x => !x.internal) })),
    observedAt: new Date().toISOString(),
  };
}

module.exports = { telemetry, processes, network, storage, services, containers, sensors };
