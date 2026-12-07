# SafeNestT Commander local dashboard

A local-first, read-only device dashboard served on 127.0.0.1:4392. It reports host telemetry, process snapshots, service health, and the dashboard's own startup activity. It does not currently expose remote terminal, file transfer/editing, or desktop-control actions.

## Runtime

The user service runs usage-server.cjs from this directory. The server binds to loopback only:

- GET / — Commander dashboard
- GET /usage — owner usage page
- GET /api/status — local CPU, memory, disk, network-interface, and uptime snapshot
- GET /api/processes — bounded read-only process snapshot
- GET /api/activity — resource warnings, service states, and dashboard startup events
- GET /api/usage — owner-authenticated usage snapshot
- GET /api/usage/live — owner-authenticated live usage view
- POST /api/usage/reset — owner-authenticated, same-origin usage reset

The usage routes require a valid Cloudflare Access JWT in the Cf-Access-Jwt-Assertion header. Reset additionally requires a same-origin JSON POST. The local UI does not store or display the assertion.

## Owner configuration

Create usage-controls/access-config.json from usage-controls/access-config.example.json and fill in:

- origin: the exact HTTPS origin configured for the Commander dashboard
- issuer: the Cloudflare Access team issuer URL
- audience: the Access application's audience tag
- owners: SHA-256 hex digests of normalized owner email addresses (trimmed and lowercased)

Keep access-config.json private. It is ignored by Git. Never commit ovhcloudApi.env, tunnel profiles, local usage policy, audit logs, or credentials.

## Service monitoring

The activity view monitors:

- safenestt-commander-ui.service
- safenestt-commander-mcp.service
- desktop-commander-remote.service

These are systemd user services. A status of inactive or failed is reported as a warning; the dashboard does not restart services or change their configuration.

## Security boundaries

- The dashboard server binds to 127.0.0.1; use the separately configured access tunnel/reverse proxy rather than exposing the Node listener directly.
- Host telemetry and process information are read-only.
- Terminal, file, and desktop control surfaces remain disabled until an authenticated, scoped gateway, explicit approval flow, and operation-level audit trail are implemented.
- usage-audit.jsonl currently records dashboard startup events only. It is not a complete MCP or remote-action audit log.
- Usage limits displayed by the dashboard are policy metadata; they are not proof of gateway-side enforcement unless the gateway confirms that integration.

## Local tests

Run: node --test commander-ui.test.cjs usage-controls/commander-usage.test.cjs

The test suite covers dashboard navigation boundaries, monitored service names, usage ownership checks, same-origin reset protection, and shared MCP usage accounting.
