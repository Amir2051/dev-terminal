# SafeNestT Commander live operations dashboard

A local-first, read-only dashboard served on 127.0.0.1:4392. The browser UI refreshes live host data every five seconds.

## Live API

- GET / — responsive operations dashboard
- GET /api/status — OS, CPU utilization, load, memory, root filesystem, uptime
- GET /api/processes — top 60 local processes with CPU, memory, RSS, parent PID and state
- GET /api/services — systemd user + system service inventory
- GET /api/containers — Docker container state, image, health, published ports, and sampled CPU/memory/network/block-I/O stats
- GET /api/network — interface addresses, RX/TX byte counters, sampled rates and socket summary
- GET /api/storage — mounted filesystem inventory and capacity
- GET /api/sensors — available hardware sensor readings
- GET /api/activity — host resource alerts, selected service states and dashboard startup events; unhealthy containers are flagged from the Docker feed in the UI
- GET /usage — owner usage page
- GET /api/usage — usage policy and forwarded-request estimate
- GET /api/usage/live — owner-authenticated live usage snapshot
- POST /api/usage/reset — owner-authenticated, same-origin usage reset

The live host feeds are read-only. Missing hardware sensor data is reported as unavailable; the dashboard does not fabricate readings.

## Monitored SafeNestT services

The activity view checks the actual UI tunnel service, cloudflared-commander.service, along with the Commander UI, MCP gateway, Desktop Commander agent, Hermes engine, SafeNestT backend and investigation engine.

## Security boundaries

- Dashboard Node listener binds to 127.0.0.1; use the separately configured Cloudflare Access tunnel.
- Process, service, container, network, storage and sensor data are read-only.
- Terminal, remote file operations and desktop input/streaming remain disabled until authenticated, scoped gateways, explicit approvals and operation-level audit records are implemented.
- Dashboard startup events are not a complete MCP, terminal, remote desktop or file-operation audit trail.
- Usage policy metadata is not proof of gateway-side enforcement.

## Owner configuration

Create usage-controls/access-config.json from usage-controls/access-config.example.json and set the exact HTTPS origin, Cloudflare Access issuer, application audience and SHA-256 digests of normalized owner email addresses. Keep the private file out of Git.

## Tests

Run: node --test commander-ui.test.cjs usage-controls/commander-usage.test.cjs
