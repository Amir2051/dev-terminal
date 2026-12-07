'use strict';

const { mkdirSync } = require('node:fs');
const { homedir } = require('node:os');
const { dirname, join } = require('node:path');
const { DatabaseSync } = require('node:sqlite');
const { randomUUID } = require('node:crypto');

function openUsage(file = join(homedir(), '.local/state/safenestt-commander/usage.sqlite')) {
    mkdirSync(dirname(file), { recursive: true, mode: 0o700 });
    const previousMask = process.umask(0o077);
    let db;
    try {
        db = new DatabaseSync(file);
        db.exec(`
            PRAGMA busy_timeout = 5000;
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS gateway (id INTEGER PRIMARY KEY CHECK(id = 1), pid INTEGER NOT NULL, seen INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS usage_event (
                id INTEGER PRIMARY KEY, kind TEXT NOT NULL, at TEXT NOT NULL,
                pid INTEGER, call TEXT, actor TEXT
            );
            CREATE INDEX IF NOT EXISTS usage_event_call ON usage_event(call, kind);
            CREATE INDEX IF NOT EXISTS usage_event_kind_time ON usage_event(kind, at);
        `);
    } finally {
        process.umask(previousMask);
    }
    const insert = db.prepare('INSERT INTO usage_event(kind, at, pid, call, actor) VALUES (?, ?, ?, ?, ?)');
    const cutoff = db.prepare("SELECT id, at FROM usage_event WHERE kind = 'reset' AND at >= ? ORDER BY id DESC LIMIT 1");
    const active = db.prepare(`
        SELECT pid, COUNT(*) AS count
        FROM usage_event started
        WHERE started.kind = 'started' AND NOT EXISTS (
            SELECT 1 FROM usage_event finished WHERE finished.call = started.call AND finished.kind IN ('failed', 'succeeded')
        )
        GROUP BY pid
    `);
    const heartbeat = db.prepare('INSERT INTO gateway VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET pid = excluded.pid, seen = excluded.seen');
    const gateway = db.prepare('SELECT seen FROM gateway WHERE id = 1');
    const counts = db.prepare(`
        SELECT count(*) AS calls,
               count(*) FILTER (WHERE finished.kind = 'succeeded') AS successful,
               count(*) FILTER (WHERE finished.kind = 'failed') AS failed
        FROM usage_event started
        LEFT JOIN usage_event finished ON finished.call = started.call AND finished.kind IN ('failed', 'succeeded')
        WHERE started.kind = 'started' AND started.at >= ? AND started.id > ?
    `);
    function snapshot() {
        const now = new Date().toISOString();
        const day = now.slice(0, 10);
        db.exec('BEGIN');
        try {
            const reset = cutoff.get(day);
            const result = counts.get(day, reset?.id ?? 0);
            const inFlight = active.all().reduce((sum, { pid, count }) => {
                try {
                    process.kill(pid, 0);
                    return sum + count;
                } catch (error) {
                    if (error.code !== 'ESRCH') throw error;
                    return sum;
                }
            }, 0);
            db.exec('COMMIT');
            return { ...result, inFlight, day, lastResetAt: reset?.at ?? null };
        } catch (error) {
            db.exec('ROLLBACK');
            throw error;
        }
    }
    return {
        heartbeat() { heartbeat.run(process.pid, Date.now()); },
        online() { return (gateway.get()?.seen ?? 0) > Date.now() - 15000; },
        start() {
            const call = randomUUID();
            insert.run('started', new Date().toISOString(), process.pid, call, null);
            return call;
        },
        finish(call, failed) {
            insert.run(failed ? 'failed' : 'succeeded', new Date().toISOString(), null, call, null);
        },
        reset(actor) {
            insert.run('reset', new Date().toISOString(), null, null, actor);
            return snapshot();
        },
        snapshot,
        close() { db.close(); },
    };
}

module.exports = { openUsage };
