'use strict';

const { spawn } = require('node:child_process');
const { createInterface } = require('node:readline');
const { openUsage } = require('./commander-usage.cjs');

const entry = process.argv[2];
if (!entry) throw new Error('A Desktop Commander entry point is required');
const usage = openUsage(process.env.SAFENESTT_COMMANDER_USAGE_DB);
const child = spawn(process.execPath, [entry, ...process.argv.slice(3)], {
    stdio: ['pipe', 'pipe', 'inherit'],
});
const pending = new Map();
function heartbeat() {
    try { usage.heartbeat(); } catch { console.error('Commander usage heartbeat unavailable'); }
}
child.on('spawn', heartbeat);
const timer = setInterval(heartbeat, 5000);
timer.unref();
const output = (response) => process.stdout.write(JSON.stringify(response) + '\n');
const input = createInterface({ input: process.stdin });
const responses = createInterface({ input: child.stdout });

input.on('line', (line) => {
    let request;
    try { request = JSON.parse(line); } catch { child.stdin.write(line + '\n'); return; }
    if (request?.method === 'tools/call' && request.id !== undefined) {
        if (request.params?.name === 'get_usage_stats') {
            try {
                const stats = usage.snapshot();
                const text = [
                    'SafeNestT Commander usage · ' + stats.day + ' UTC',
                    'Tool calls: ' + stats.calls,
                    'Successful: ' + stats.successful,
                    'Failed: ' + stats.failed,
                    'Active tool calls: ' + stats.inFlight,
                    'Last reset: ' + (stats.lastResetAt ?? 'None today'),
                ].join('\n');
                output({ jsonrpc: '2.0', id: request.id, result: { content: [{ type: 'text', text }] } });
            } catch {
                output({ jsonrpc: '2.0', id: request.id, error: { code: -32603, message: 'Commander usage unavailable' } });
            }
            return;
        }
        try {
            pending.set(request.id, usage.start());
        } catch {
            console.error('Commander usage recording unavailable');
        }
    }
    child.stdin.write(line + '\n');
});
responses.on('line', (line) => {
    try {
        const response = JSON.parse(line);
        if (('error' in response || 'result' in response) && pending.has(response.id)) {
            const call = pending.get(response.id);
            pending.delete(response.id);
            usage.finish(call, Boolean(response.error || response.result?.isError));
        }
    } catch {
        console.error('Commander could not record a tool response');
    }
    process.stdout.write(line + '\n');
});
input.on('close', () => child.stdin.end());
child.stdin.on('error', () => {});
child.on('error', () => { process.exitCode = 1; });
child.on('close', (code) => {
    for (const call of pending.values()) {
        try { usage.finish(call, true); } catch { console.error('Commander could not record an interrupted call'); }
    }
    clearInterval(timer);
    usage.close();
    input.close();
    process.stdin.pause();
    process.exitCode = code ?? 1;
});
for (const signal of ['SIGINT', 'SIGTERM']) {
    process.on(signal, () => child.kill(signal));
}
