'use strict';

const { createOwnerCheck } = require('./commander-access.cjs');
const { openUsage } = require('./commander-usage.cjs');

function createUsageHandler({ checkOwner, usage, origin }) {
    function respond(res, status, value) {
        res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
        res.end(JSON.stringify(value));
    }
    return async function handleUsage(req, res, route) {
        const isReset = route === '/api/usage/reset';
        if (req.method !== (isReset ? 'POST' : 'GET')) {
            res.setHeader('Allow', isReset ? 'POST' : 'GET');
            return respond(res, 405, { error: 'Method not allowed' });
        }
        if (isReset && (req.headers.origin !== origin || req.headers['content-type'] !== 'application/json')) {
            return respond(res, 403, { error: 'Open the Commander dashboard to reset usage' });
        }
        try {
            const subject = await checkOwner(req.headers['cf-access-jwt-assertion']);
            if (!subject) return respond(res, 403, { error: 'Owner sign-in required' });
            if (!usage.online()) return respond(res, 503, { error: 'Commander plugin gateway is offline' });
            const snapshot = isReset ? usage.reset(subject) : usage.snapshot();
            respond(res, 200, snapshot);
        } catch {
            respond(res, 503, { error: 'Commander usage unavailable' });
        }
    };
}

function configure(config) {
    return createUsageHandler({
        checkOwner: createOwnerCheck(config),
        usage: openUsage(process.env.SAFENESTT_COMMANDER_USAGE_DB),
        origin: config.origin,
    });
}

module.exports = { configure, createUsageHandler };
