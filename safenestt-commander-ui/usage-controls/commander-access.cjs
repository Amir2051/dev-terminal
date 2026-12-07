'use strict';

const { createHash, createPublicKey, verify } = require('node:crypto');

function createOwnerCheck({ issuer, audience, owners, fetchKeys = fetch, now = Date.now }) {
    let keys = [], refreshAt = 0;
    const allowed = new Set(owners);
    return async function owner(assertion) {
        if (typeof assertion !== 'string' || assertion.length > 8192 || !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(assertion)) return null;
        try {
            const [header, payload, signature] = assertion.split('.');
            const decode = (part) => JSON.parse(Buffer.from(part, 'base64url').toString());
            const { alg, kid } = decode(header);
            const claims = decode(payload);
            const time = Math.floor(now() / 1000);
            if (alg !== 'RS256' || typeof kid !== 'string' || claims.iss !== issuer ||
                !Array.isArray(claims.aud) || !claims.aud.includes(audience) ||
                !Number.isInteger(claims.exp) || claims.exp <= time ||
                (claims.nbf !== undefined && (!Number.isInteger(claims.nbf) || claims.nbf > time)) ||
                typeof claims.email !== 'string' || typeof claims.sub !== 'string' || !claims.sub) return null;
            const identity = createHash('sha256').update(claims.email.trim().toLowerCase()).digest('hex');
            if (!allowed.has(identity)) return null;
            if (refreshAt <= now()) {
                const response = await fetchKeys(issuer + '/cdn-cgi/access/certs', { signal: AbortSignal.timeout(4000), redirect: 'error' });
                if (!response.ok) return null;
                keys = (await response.json()).keys;
                refreshAt = now() + 5 * 60 * 1000;
            }
            const jwk = keys.find((key) => key.kid === kid && key.kty === 'RSA');
            if (!jwk || !verify('RSA-SHA256', Buffer.from(header + '.' + payload), createPublicKey({ key: jwk, format: 'jwk' }), Buffer.from(signature, 'base64url'))) return null;
            return claims.sub;
        } catch {
            return null;
        }
    };
}

module.exports = { createOwnerCheck };
