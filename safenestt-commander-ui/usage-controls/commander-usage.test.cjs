'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const { mkdtempSync, rmSync } = require('node:fs');
const { join } = require('node:path');
const { tmpdir } = require('node:os');
const { generateKeyPairSync, createHash, sign } = require('node:crypto');
const { openUsage } = require('./commander-usage.cjs');
const { createOwnerCheck } = require('./commander-access.cjs');
const { createUsageHandler } = require('./commander-usage-http.cjs');

test('dashboard and plugin share the reset and retain active calls', () => {
    const directory = mkdtempSync(join(tmpdir(), 'commander-'));
    const file = join(directory, 'usage.sqlite');
    const plugin = openUsage(file);
    const dashboard = openUsage(file);
    try {
        assert.equal(dashboard.online(), false);
        plugin.heartbeat();
        assert.equal(dashboard.online(), true);
        const before = plugin.start();
        assert.equal(dashboard.snapshot().calls, 1);
        const reset = dashboard.reset('owner');
        assert.equal(reset.calls, 0);
        assert.equal(reset.inFlight, 1);
        plugin.finish(before, false);
        assert.equal(plugin.snapshot().successful, 0);
        plugin.finish(plugin.start(), true);
        assert.equal(dashboard.snapshot().failed, 1);
        assert.equal(dashboard.snapshot().inFlight, 0);
        assert.equal(dashboard.snapshot().lastResetAt, reset.lastResetAt);
    } finally {
        plugin.close();
        dashboard.close();
        rmSync(directory, { recursive: true, force: true });
    }
});

test('only a signed, unexpired assertion for the Commander owner is accepted', async () => {
    const owner = 'owner@example.test';
    const issuer = 'https://access.example.test';
    const now = Date.now();
    const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
    const key = { ...publicKey.export({ format: 'jwk' }), kid: 'test' };
    const check = createOwnerCheck({
        issuer, audience: 'commander', owners: [createHash('sha256').update(owner).digest('hex')],
        now: () => now, fetchKeys: async () => ({ ok: true, json: async () => ({ keys: [key] }) }),
    });
    function assertion(overrides = {}) {
        const encode = (value) => Buffer.from(JSON.stringify(value)).toString('base64url');
        const text = encode({ alg: 'RS256', kid: 'test' }) + '.' + encode({
            iss: issuer, aud: ['commander'], exp: Math.floor(now / 1000) + 60, email: owner, sub: 'actor', ...overrides,
        });
        return text + '.' + sign('RSA-SHA256', Buffer.from(text), privateKey).toString('base64url');
    }
    assert.equal(await check(assertion()), 'actor');
    assert.equal(await check(assertion({ aud: ['other'] })), null);
    assert.equal(await check(assertion({ email: 'other@example.test' })), null);
    assert.equal(await check(assertion({ exp: Math.floor(now / 1000) })), null);
    assert.equal(await check(assertion().replace(/[^.]+$/, 'fake')), null);
});

test('usage endpoint requires owner and reset requires a same-origin POST', async () => {
    const origin = 'https://commander.example.test';
    let resets = 0;
    const handle = createUsageHandler({
        checkOwner: async (token) => token === 'valid' ? 'actor' : null,
        usage: { online: () => true, snapshot: () => ({}), reset: () => (++resets, {}) },
        origin,
    });
    const request = async (method, headers, route = '/api/usage/reset') => {
        let status;
        await handle({ method, headers }, { setHeader() {}, writeHead(code) { status = code; }, end() {} }, route);
        return status;
    };
    const headers = { 'cf-access-jwt-assertion': 'valid', 'content-type': 'application/json', origin };
    assert.equal(await request('GET', headers), 405);
    assert.equal(await request('POST', { ...headers, origin: 'https://other.example.test' }), 403);
    assert.equal(await request('POST', { ...headers, 'cf-access-jwt-assertion': 'invalid' }), 403);
    assert.equal(await request('GET', {}, '/api/usage/live'), 403);
    assert.equal(await request('POST', headers), 200);
    assert.equal(resets, 1);
});

test('MCP relay forwards tools and reports the same daily usage after a dashboard reset', async (t) => {
    const { spawn } = require('node:child_process');
    const { writeFileSync } = require('node:fs');
    const { createInterface } = require('node:readline');
    const { once } = require('node:events');
    const directory = mkdtempSync(join(tmpdir(), 'commander-relay-'));
    const file = join(directory, 'usage.sqlite');
    const stub = join(directory, 'stub.cjs');
    writeFileSync(stub, `
        require('node:readline').createInterface({ input: process.stdin }).on('line', line => {
            const { id } = JSON.parse(line);
            process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, result: { forwarded: true } }) + '\\n');
        });
    `);
    const dashboard = openUsage(file);
    const relay = spawn(process.execPath, [join(__dirname, 'commander-mcp.cjs'), stub], {
        env: { ...process.env, SAFENESTT_COMMANDER_USAGE_DB: file },
        stdio: ['pipe', 'pipe', 'inherit'],
    });
    const exit = once(relay, 'exit');
    const responses = createInterface({ input: relay.stdout });
    t.after(async () => {
        relay.stdin.end();
        await exit;
        dashboard.close();
        rmSync(directory, { recursive: true, force: true });
    });
    async function request(id, name) {
        const response = once(responses, 'line');
        relay.stdin.write(JSON.stringify({ jsonrpc: '2.0', method: 'tools/call', id, params: { name } }) + '\n');
        return JSON.parse((await response)[0]);
    }
    assert.equal((await request(1, 'list_sessions')).result.forwarded, true);
    assert.equal(dashboard.online(), true);
    assert.equal(dashboard.snapshot().calls, 1);
    assert.match((await request(2, 'get_usage_stats')).result.content[0].text, /Tool calls: 1/);
    dashboard.reset('owner');
    assert.match((await request(3, 'get_usage_stats')).result.content[0].text, /Tool calls: 0/);
    assert.equal(dashboard.snapshot().calls, 0);
});
