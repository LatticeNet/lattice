# Design 33: non-intrusive service and workload auto-discovery

Status: superseded. Design 34 replaced its storage and wire format and built a first collector; [design 35](design-35-service-ledger.md) replaces the discovery plan.
Date: 2026-11-24.
Reference: `lattice-sdk/model/model.go` (`HostFacts`, `Node`), `lattice-node-agent/internal/hostfacts`, `lattice-node-agent/internal/singboxlive` (design 19), `lattice-node-agent/internal/guardreality`, `lattice-server/internal/server/node_status.go`, `design-22-layered-surfaces-and-expiry.md`, `design-32-network-and-monitoring-console.md`.

## Summary

Lattice already discovers host hardware (`HostFacts`, design 04), firewall truth (`GuardNodeReality`), and `sing-box` configuration plus liveness (`singboxdiscover`, `singboxlive`, design 19). Everything else running on a managed host is invisible to the control plane. In production on 2026-11-24, the fleet runs Docker containers (`nezha-dashboard`, `vaultwarden`), reverse proxies and static sites (`nginx` serving `bark.roobli.org`, `nezha.roobli.org`, `lattice.roobli.org`, and the `lichenfolio.com` self-steal sites; `caddy` serving `git.roobli.org`), notification and infrastructure daemons (`bark-server`, `forgejo`, `frps`, `realm`, `dnsproxy`, `unbound`, `tailscaled`), and control-plane liveness components (`lattice-witness`, `lattice-server`, `lattice-probe`). None of those appear in the console, and retiring `sing-box` on pure-management nodes (`cd-hs-sh`, `gomami-jpn-pulse-nano`, `DMIT-pro-malibu`) immediately turned all three nodes `degraded` because design 19 treats `sing-box` as the only first-class service liveness signal.

This design adds a read-only, zero-intrusion service and workload discovery pipeline (`internal/servicediscover`) inside `lattice-node-agent`, a compact delta-reported inventory model in `lattice-sdk`, server-side ingestion and query endpoints in `lattice-server`, and a per-node plus fleet-wide Services surface in `lattice-dashboard`.

Four architectural rules keep the design small, trustworthy, and safe:

1. **Observe the live kernel and supervisor first; never require workload changes.** Discovery reads `/proc` plus `ss`, `systemctl`, Docker Engine local UNIX socket (read-only `GET /containers/json`), and passive config parsers for `nginx`, `caddy`, `realm`, `frps`, and TLS certificate metadata. Workloads do not need SDKs, sidecars, or restart hooks to be discovered.
2. **Separate observed reality from optional declared metadata.** A host or container may carry an optional drop-in file (`/etc/lattice/services.d/*.json`) or Docker labels (`org.latticenet.service.*`) to attach human intent (`owner`, `workload_group`, `repo`, `health_url`, `criticality`), such as tagging `notes.lichenfolio.com` as part of the `lichenfolio.com` site group. Declared entries never overwrite observed state; when a declared service is absent from observed sockets/units, the control plane flags drift instead of inventing a healthy service.
3. **Correlate reverse proxies, containers, and local backends into edges.** Instead of listing `nginx`, `docker-proxy:8008`, and `sing-box:443` as disconnected rows, a deterministic local linker matches `proxy_pass` and `sing-box` REALITY handshake targets against local listeners, surfacing end-to-end chains such as `nginx:443 (nezha.roobli.org) -> 127.0.0.1:8008 (docker:nezha-dashboard)` and `sing-box:443 (notes.lichenfolio.com) -> nginx 127.0.0.1:8443 (/var/www/site-notes)`.
4. **Never leak secrets, never degrade on unconfigured services, and stay quiet on the wire.** Config parsers extract only structural fields (listen address, server name, upstream host/port, webroot, cert subject/not_after/sha256) and never ship raw config text, passwords, tokens, or private keys. Snapshots carry a canonical SHA-256 `snapshot_hash`; the agent only POSTs a full snapshot when the hash changes or after a 30-minute resync window.

## Problem statement and fleet evidence

The 2026-11-24 fleet audit across 33 registered nodes exposed four concrete blind spots:

- **Invisible core infrastructure**: `gomami-jpn-pulse-nano` runs `nginx` (`bark.roobli.org`, `nezha.roobli.org`), `bark-server` (`127.0.0.1:7001`), Docker `nezha-dashboard` (`127.0.0.1:8008`), `frps` (`3999/4000`), and `lattice-witness` (the dead-man switch watching `lattice-ready.roobli.org`), yet Lattice only showed `sing-box`. `aws-lightsail-forgejo` runs `caddy` + `forgejo` (`git.roobli.org`) and showed zero services. `DMIT-pro-malibu` runs two `dnsproxy` DoH/DoT units (`2053`, `2096`, `8443`) and `realm` (`3433 -> aaitr-att:3434`).
- **Invisible web and business workloads**: `DMIT-eb-wee`, `Akkocloud-UK`, and `LegendVPS-SG-EVO` now host Let's Encrypt TLS 1.3 static sites under `lichenfolio.com` behind `sing-box:443` self-steal handshakes (`127.0.0.1:8443`), and future hosts will run additional web applications and APIs. Operators had to track webroots, domains, and certificate expiry dates by hand in vault markdown files.
- **Stale and forgotten services escape notice**: `DMIT-eb-wee` and `DMIT-pro-malibu` had idle `frps` daemons (zero clients, exposed on ports `7000/7443/7500/7780`) and an abandoned `croc relay` process (`9009-9013`) running for months while scanners probed them daily.
- **Single-service liveness creates false degradations**: Design 19 only probes `sing-box.service`. When `sing-box` was retired on `cd-hs-sh`, `pulse-nano`, and `pro-malibu`, all three nodes turned `degraded` until `LATTICE_SINGBOX_DISCOVER` was manually flipped to `0`. Meanwhile, if `bark-server`, `lattice-witness`, `forgejo`, `dnsproxy`, or `nginx` dies today, `node_status.go` still reports `online`.

## Goals and non-goals

### Goals

- Auto-discover running services, listening sockets, Docker containers, reverse-proxy virtual hosts, TLS certificates (expiry + SHA-256 fingerprint), and local forwarding chains without modifying target services.
- Cover out of the box: `docker` containers (`nezha-dashboard`, `vaultwarden`, generic containers), `nginx`, `caddy`, `bark-server`, `forgejo`, `frps`, `realm`, `dnsproxy`, `unbound`, `coredns`, `lattice-witness`, `lattice-server`, `lattice-probe`, `lattice-agent`, `knockd`, `tailscaled`, `nezha-agent`, `sing-box`, `xray`, `mihomo`, plus arbitrary systemd/container/listening business workloads.
- Support optional, non-intrusive metadata drop-ins (`/etc/lattice/services.d/*.json`) and Docker labels (`org.latticenet.service.*`) for business grouping, ownership, and opt-in liveness alerting.
- Feed discovered TLS certificates into design 22's expiry surface ("telling the operator what runs out") and feed discovered public TCP/HTTPS endpoints into design 32's monitoring target picker (so non-proxy nodes offer `nginx:443` or `dnsproxy:2096` instead of a deleted `sing-box` port).
- Preserve pure Go, zero CGo, bounded timeouts and output caps, and fail-closed redaction.

### Non-goals

- Starting, stopping, restarting, or editing discovered services (that belongs to explicit operator tasks or specialized plugins like `vpn-core`).
- Deep APM tracing, request profiling, or container image vulnerability scanning.
- Replacing `singboxdiscover` or `vpn-core`'s line catalogue; `servicediscover` references `sing-box` as a summary service node and links its self-steal / proxy ports without duplicating per-user line management.
- Automatic `degraded` status on every stopped daemon. Only services explicitly marked `critical: true` (or `sing-box` while `singbox_discover` is active) may degrade a node.

## Architecture: three-layer zero-intrusion discovery

```text
+-------------------------------------------------------------------+
| lattice-node-agent (every 60s local scan, POST only on hash diff) |
|                                                                   |
|  Layer 1: Read-only Host Collectors (bounded timeout & bytes)     |
|    - socketCollector:  ss -H -tulpn + /proc/<pid>/{exe,cmdline}   |
|    - systemdCollector: systemctl list-units + show (filtered)     |
|    - dockerCollector:  unix GET /var/run/docker.sock (no CLI dep) |
|    - webCollector:     nginx -T (redacted AST) / Caddyfile parse  |
|    - forwardCollector: /etc/realm/*.toml, /opt/realm/*.toml, frps |
|    - tlsCollector:     x509 read of referenced cert PEM files     |
|                                                                   |
|  Layer 2: Deterministic Classifier & Local Edge Linker            |
|    - Signature registry (exe/unit/image/port -> canonical kind)   |
|    - Exposure classifier (loopback / tailnet / docker / public)   |
|    - Local edge linker (nginx proxy_pass, sing-box handshake,     |
|      realm remote, docker port map -> ServiceEdge[])              |
|                                                                   |
|  Layer 3: Optional Declarative Overlay (never overrides truth)    |
|    - /etc/lattice/services.d/*.json                               |
|    - Docker labels: org.latticenet.service.*                      |
|    - Emits drift warnings when declared service is not observed   |
+-------------------------------------------------------------------+
                 |  POST /api/agent/services (delta hash)
                 v
+-------------------------------------------------------------------+
| lattice-server                                                    |
|  - store: per-node ServiceSnapshot in state-hot.db (bbolt bucket) |
|  - API: GET /api/services, GET /api/nodes/{id}/services,          |
|         GET /api/services/certs, GET /api/services/drift          |
|  - Hooks: design-22 cert expiry alerts, design-32 check targets,  |
|           opt-in critical service degradation in node_status.go   |
+-------------------------------------------------------------------+
```

### Layer 1: read-only host collectors

Every collector lives under `lattice-node-agent/internal/servicediscover/` and accepts an injectable `Source` struct (mirroring `guardreality.Source` and `singboxlive.Source`) so all parsing and correlation logic is 100% unit-testable with fixture inputs and zero host dependencies.

1. **Socket and process collector (`sockets.go`)**:
   - Runs `ss -H -tulpn` via `guardreality.RunBoundedCommand` (3s timeout, 1 MiB cap) to collect every listening TCP socket and bound UDP socket with owning PID and process name.
   - For each unique PID, reads `/proc/<pid>/exe` (`os.Readlink`), `/proc/<pid>/cmdline` (argv0 plus safe non-secret flags such as `-c <path>`), `/proc/<pid>/cgroup` (to detect Docker/containerd membership), and `/proc/<pid>/stat` (process start time).
   - Never reads `/proc/<pid>/environ` (prevents accidental credential scraping from env vars).
   - Classifies each bound address into an exposure scope:
     - `loopback`: `127.0.0.0/8`, `::1`
     - `tailnet`: `100.64.0.0/10`, `fd7a:115c:a1e0::/48`, or `%tailscale0`
     - `private`: RFC 1918 / `docker0` / bridge IPs
     - `public`: `0.0.0.0`, `::`, or public unicast interface IP

2. **Systemd unit collector (`systemd.go`)**:
   - Runs one single call: `systemctl list-units --type=service --all --no-pager --no-legend --plain` (3s timeout, 512 KiB cap).
   - Filters out OS noise via a built-in denylist prefix table (`systemd-*`, `getty@*`, `serial-getty@*`, `user@*`, `dbus*`, `polkit*`, `cron*`, `rsyslog*`, `unattended-upgrades*`, `irqbalance*`, `acpid*`, `qemu-guest-agent*`, `cloud-init*`, `snapd*`, `udisks*`, `ModemManager*`), keeping units that either match a known signature, own a listening socket, are referenced by a drop-in manifest, or are in `failed` state.
   - Calls `systemctl show -p Id,ActiveState,SubState,UnitFileState,MainPID,NRestarts,ExecMainStartTimestampMonotonic,FragmentPath <units...>` in one batched invocation (never N subprocesses per unit).

3. **Docker container collector (`docker.go`)**:
   - Probes `/var/run/docker.sock` directly over Go `net.Dial("unix", ...)` with an `http.Client` (2s timeout, 1 MiB response cap) calling `GET /containers/json?all=1`. Pure Go, zero CLI spawning, zero CGo.
   - If the socket does not exist or returns `EACCES`, records `docker_probe: "unavailable"` without failing the scan.
   - Extracts only safe metadata: container ID (12-char prefix), name, image repo/tag, state (`running`/`exited`/`restarting`), status string, port bindings (`host_ip:host_port -> container_port/proto`), networks, and ONLY labels prefixed with `org.latticenet.` or `com.docker.compose.{project,service}`. Container `Env` is NEVER requested or read.

4. **Reverse-proxy and web-site collector (`web.go`)**:
   - **nginx**: If `nginx` is running, reads `/etc/nginx/nginx.conf` and its `include` glob files directly in Go (or invokes `nginx -T` only as a bounded fallback if includes use dynamic paths). Extracts per `server {}` block: `listen` addresses/ports, `server_name[]`, `root` path, `ssl_certificate` path, and `location -> proxy_pass` target URLs (host + port only, stripping any embedded credentials or query strings).
   - **caddy**: If `caddy` is running, checks the local admin API `http://127.0.0.1:2019/config/` (only if bound to loopback, 1s timeout) or parses `/etc/caddy/Caddyfile` to extract site hostnames, `reverse_proxy` upstream targets, and `root` directives.
   - This automatically discovers:
     - `bark.roobli.org` -> `127.0.0.1:7001` (`bark-server`) on `pulse-nano`
     - `nezha.roobli.org` -> `127.0.0.1:8008` (`docker:nezha-dashboard`) on `pulse-nano`
     - `git.roobli.org` -> `127.0.0.1:3000` (`forgejo`) on `aws-lightsail-forgejo`
     - `lattice.roobli.org` & `lattice-ready.roobli.org` -> `127.0.0.1:8088` (`docker:lattice-server`) on `lcp`
     - `notes.lichenfolio.com`, `archive.lichenfolio.com`, `atlas.lichenfolio.com` on `127.0.0.1:8443` with their `/var/www/site-*` webroots on `eb-wee`, `akkocloud-uk`, and `legend-sg`!

5. **Forwarder and tunnel collector (`forwarders.go`)**:
   - **realm**: Parses `/etc/realm/*.toml` and `/opt/realm/*.toml` to extract `[[endpoints]]` (`listen`, `remote`, `use_udp`) without exposing anything else.
   - **frps**: Parses the `-c <path>` TOML/INI file from the `frps` cmdline to extract `bindPort`, `vhostHTTPPort`, `vhostHTTPSPort`, `webServer.port`, and `allowPorts`, explicitly discarding `auth.token` and `webServer.password`.
   - **dnsproxy**: Parses systemd `ExecStart` flags (`-l`, `-p`, `--https-port`, `--tls-port`, `--tls-crt`) to capture DoH/DoT ports and certificate paths without leaking upstream auth tokens.
   - **sing-box / xray**: Reads only inbound `type`, `listen_port`, `tls.server_name`, `tls.certificate_path`, and `tls.reality.handshake.{server,server_port}` (never UUIDs, passwords, or private keys) so `servicediscover` can draw the `sing-box:443 -> nginx:8443 (notes.lichenfolio.com)` self-steal link.

6. **TLS certificate inspector (`certs.go`)**:
   - Deduplicates every certificate path referenced by `nginx`, `caddy`, `dnsproxy`, and `sing-box` (plus `/etc/letsencrypt/live/*/cert.pem` if referenced), parses the leaf `x509.Certificate` in pure Go (`crypto/x509`), and records:
     - `path` (canonical path)
     - `dns_names[]` (SANs)
     - `issuer_cn` (e.g. `E6`, `R11`, `Let's Encrypt`)
     - `not_before`, `not_after`
     - `sha256_fingerprint` (lowercase hex, directly useful for auditing Hysteria2 pins and detecting post-renewal drift!)
   - Never reads private key files (`privkey.pem`, `*.key`).

### Layer 2: deterministic signature classifier and edge linker

Each raw process, unit, container, or vhost is collapsed into a canonical `model.DiscoveredService` entry using a deterministic signature table ordered from most specific to generic:

| Canonical `kind` | Category | Match rule (exe / unit / Docker image) | Extra structured facts captured |
|---|---|---|---|
| `nezha-dashboard` | `monitoring` | image `ghcr.io/nezhahq/nezha*` or exe `dashboard` | container ID, HTTP/gRPC port |
| `nezha-agent` | `monitoring` | unit `nezha-agent*` or exe `nezha-agent` | active state, restarts |
| `lattice-server` | `control-plane` | image `*lattice-server*` or unit `lattice-server*` | listen port, container/unit state |
| `lattice-probe` | `control-plane` | image `*lattice-probe*` | unix socket path, container state |
| `lattice-witness` | `control-plane` | unit `lattice-witness*` or exe `lattice-witness` | target URL host (redacted query/auth), state |
| `lattice-agent` | `control-plane` | unit `lattice-agent*` | self version, active state |
| `bark-server` | `notification` | unit `bark-server*` or exe `bark-server*` | listen addr/port |
| `forgejo` | `git` | unit `forgejo*` or image `*forgejo*` | listen addr/port, SSH port |
| `nginx` | `web-proxy` | unit `nginx*` or exe `nginx` | vhost list (`domains`, `webroot`, `upstreams`, `cert`) |
| `caddy` | `web-proxy` | unit `caddy*` or exe `caddy` | site list (`domains`, `webroot`, `upstreams`) |
| `static-site` | `workload` | emitted per nginx/caddy vhost with `root` and no `proxy_pass` (e.g. `notes.lichenfolio.com`) | `fqdn`, `webroot`, `cert_not_after`, `front_proxy` |
| `frps` | `tunnel` | unit `frps*` or exe `frps` | bind/vhost ports, active TCP client count from `ss` |
| `realm` | `relay` | unit `realm*` or `lattice-relay*` | endpoint count, `listen -> remote` edge list |
| `dnsproxy` | `dns` | unit `dnsproxy*` or exe `dnsproxy` | DoH/DoT/UDP ports, cert path |
| `unbound` / `coredns` | `dns` | unit or exe `unbound` / `coredns` | listen scope (`loopback` vs `public`) |
| `sing-box` / `xray` / `mihomo` | `proxy` | unit or exe match | inbound port count, self-steal handshakes |
| `tailscaled` | `mesh` | unit `tailscaled*` | UDP port, `tailscale0` presence |
| `knockd` | `security` | unit `knockd*` | active state |
| `docker-workload` | `workload` | any other Docker container (e.g. `vaultwarden`, `sub-store`) | image, ports, compose project |
| `systemd-workload` | `workload` | any other non-OS systemd unit holding a listening socket | unit name, exe basename, listen ports |
| `unmanaged-listener` | `unknown` | listening process outside systemd/docker (e.g. stray `croc relay` in `tmux`) | process name, PID, listen ports, `advisory: "unmanaged"` |

**Automatic idle / anomaly advisories (purely informational, never auto-degrade)**:
- `unmanaged-listener`: catches forgotten tmux/nohup listeners (like `croc relay` on `eb-wee` or `cd-hs-sh`).
- `idle-tunnel`: `frps` running with public `bindPort`/`webServer` open and 0 established client sockets across consecutive scans.
- `cert-expiring`: any discovered TLS cert with `not_after - now < 21d` (feeds design 22's expiry surface).
- `public-internal-service`: known loopback-only services (`bark-server`, `nezha-dashboard`, `forgejo` HTTP, `frps` dashboard `7500`) bound on `0.0.0.0` / `::`.

**Local edge linker (`linker.go`)**:
Produces `ServiceEdge` records connecting services on the same host (and optionally to external `host:port` targets):
- `nginx` vhost `proxy_pass http://127.0.0.1:8008` matches `docker-proxy` bound on `127.0.0.1:8008` -> edge `nginx(nezha.roobli.org) --reverse_proxy--> nezha-dashboard`.
- `sing-box` inbound `:443` with `reality.handshake = 127.0.0.1:8443` and `server_name = notes.lichenfolio.com` matches `nginx` vhost on `127.0.0.1:8443` -> edge `sing-box(:443) --reality_fallback--> static-site(notes.lichenfolio.com)`.
- `realm` endpoint `0.0.0.0:34100 -> 163.53.55.241:17890` -> edge `realm(:34100) --tcp_forward--> external(163.53.55.241:17890)` (which `lattice-server` can resolve to node `node_nwnkg35v7dg5uxgq` on the fleet topology map!).

### Layer 3: optional declarative overlay (for business workloads)

For future business workloads (such as a multi-service `lichenfolio.com` rollout, a Python API, or a Go worker) where process names alone do not convey business meaning, operators or deploy scripts may drop a small JSON file into `/etc/lattice/services.d/<slug>.json` (mode `0644`, max 16 KiB per file, max 64 files) or attach Docker labels:

```json
{
  "schema": "lattice.service-manifest.v1",
  "id": "lichenfolio-notes",
  "display_name": "Lichen Folio Field Notes",
  "workload_group": "lichenfolio.com",
  "owner": "cdcd",
  "repo": "https://git.roobli.org/lichenfolio.com/sites",
  "critical": false,
  "match": {
    "kind": "static-site",
    "domain": "notes.lichenfolio.com"
  },
  "health": {
    "type": "https",
    "target": "https://notes.lichenfolio.com/",
    "expect_status": 200
  }
}
```

Or on a Docker container:

```yaml
labels:
  org.latticenet.service.id: "nezha-dashboard"
  org.latticenet.service.group: "roobli-ops"
  org.latticenet.service.critical: "true"
```

Merge rules:
- If `match` binds to an observed service, Layer 3 enriches that record with `declared` metadata (`display_name`, `workload_group`, `owner`, `repo`, `critical`, `health`).
- If `match` finds NO observed service on the host, the agent still emits a service record with `presence: "declared_missing"` so the console highlights drift immediately.
- A manifest can never claim a service is `running` when Layer 1 did not observe it.

## Data model (`lattice-sdk/model/services.go`)

```go
type ServiceSnapshot struct {
	Schema       string              `json:"schema"` // "lattice.services.v1"
	NodeID       string              `json:"node_id"`
	CollectedAt  time.Time           `json:"collected_at"`
	SnapshotHash string              `json:"snapshot_hash"` // sha256 of canonicalized payload excluding CollectedAt
	Services     []DiscoveredService `json:"services"`
	Edges        []ServiceEdge       `json:"edges,omitempty"`
	Certs        []DiscoveredCert    `json:"certs,omitempty"`
	ProbeErrors  []string            `json:"probe_errors,omitempty"`
}

type DiscoveredService struct {
	ID            string            `json:"id"`             // stable deterministic key, e.g. "docker:nezha-dashboard", "site:notes.lichenfolio.com"
	Kind          string            `json:"kind"`           // canonical kind from signature table
	Category      string            `json:"category"`       // control-plane|monitoring|notification|web-proxy|workload|tunnel|relay|dns|proxy|mesh|security|unknown
	Runtime       string            `json:"runtime"`        // systemd|docker|vhost|process|declared_only
	Presence      string            `json:"presence"`       // observed|declared_matched|declared_missing
	State         string            `json:"state"`          // running|stopped|failed|restarting|unknown
	UnitName      string            `json:"unit_name,omitempty"`
	ContainerName string            `json:"container_name,omitempty"`
	Image         string            `json:"image,omitempty"`
	Endpoints     []ServiceEndpoint `json:"endpoints,omitempty"`
	Domains       []string          `json:"domains,omitempty"`
	Webroot       string            `json:"webroot,omitempty"`
	CertPaths     []string          `json:"cert_paths,omitempty"`
	RestartCount  int               `json:"restart_count,omitempty"`
	StartedAt     time.Time         `json:"started_at,omitzero"`
	Advisories    []string          `json:"advisories,omitempty"`
	Declared      *DeclaredMeta     `json:"declared,omitempty"`
}

type ServiceEndpoint struct {
	Proto    string `json:"proto"`    // tcp|udp|unix
	Address  string `json:"address"`  // "127.0.0.1", "0.0.0.0", "::", "/run/..."
	Port     int    `json:"port,omitempty"`
	Exposure string `json:"exposure"` // loopback|tailnet|private|public
}

type ServiceEdge struct {
	FromServiceID string `json:"from_service_id"`
	Relation      string `json:"relation"` // reverse_proxy|reality_fallback|tcp_forward|udp_forward|docker_publish
	ToServiceID   string `json:"to_service_id,omitempty"`
	ToAddress     string `json:"to_address,omitempty"` // populated for remote targets (e.g. realm forward)
	Domain        string `json:"domain,omitempty"`
}

type DiscoveredCert struct {
	Path        string    `json:"path"`
	DNSNames    []string  `json:"dns_names"`
	IssuerCN    string    `json:"issuer_cn"`
	NotBefore   time.Time `json:"not_before"`
	NotAfter    time.Time `json:"not_after"`
	SHA256      string    `json:"sha256"`
}
```

## Wire protocol, cadence, and storage

### Agent reporting (`lattice-node-agent`)

- **Flag / env**: `LATTICE_SERVICE_DISCOVER` (default `true` on Linux starting with the slice that ships S1; opt-out via `LATTICE_SERVICE_DISCOVER=0`).
- **Cadence**: Local collection runs every **60 seconds** (separate from the 10-second fast metrics loop) with a hard 8-second total context timeout.
- **Delta shipping**: The agent computes `snapshot_hash` over canonical JSON (`Services`, `Edges`, `Certs`, `ProbeErrors` sorted deterministically, excluding `CollectedAt`). It sends `POST /api/agent/services` only when:
  1. First scan after agent startup;
  2. `snapshot_hash` changed from the last acknowledged snapshot; or
  3. 30 minutes have elapsed since the last POST (heartbeat resync).
- **Bandwidth impact**: Typical steady-state fleet cost is ~0 bytes/min (one ~4 KB JSON POST every 30 minutes per node, or ~4.4 KB/min across 33 nodes).
- **Loop health**: Registers `stepServiceDiscover` in `agent_health.go`, following the exact pattern of `stepGuardReality`.

### Server storage (`lattice-server`)

- Persists one `ServiceSnapshot` per node inside `state-hot.db` (bbolt bucket `node_services`, keyed by `node_id`), avoiding bloating `state.json` or triggering whole-file JSON rewrites (honoring the cross-cutting dependency rule in `designs/README.md`).
- Server-side size caps: max 128 services, 256 edges, 64 certs, and 256 KiB JSON payload per node; reject oversized payloads with `413` and audit log.
- Cross-node resolution at read time: for `ServiceEdge` entries with `ToAddress` matching another registered node's public IP (or DDNS host), `lattice-server` enriches the view with `to_node_id` and `to_node_name` so `cd-hs-sh realm:34100 -> mkcloud:17890` and `eb-wee realm:3433 -> aaitr-att:3434` link automatically in the topology view.

### HTTP API (`lattice-server`)

| Method & Path | Scope | Purpose |
|---|---|---|
| `POST /api/agent/services` | agent node token | Ingests a node's `ServiceSnapshot` (validates `node_id == caller`) |
| `GET /api/services` | `node:read` | Fleet-wide filterable service catalog (`?category=`, `?kind=`, `?group=`, `?exposure=`, `?state=`, `?advisory=`, `?q=`) |
| `GET /api/nodes/{id}/services` | `node:read` | One node's full `ServiceSnapshot`, edges, certs, and cross-node resolved links |
| `GET /api/services/certs` | `node:read` | Fleet-wide TLS certificate inventory sorted by `not_after` ascending (feeds design 22 expiry card) |
| `GET /api/services/drift` | `node:read` | Lists `declared_missing` services and active advisories (`unmanaged-listener`, `idle-tunnel`, `public-internal-service`) |

## Integration with existing Lattice capabilities

1. **Fixing the `singboxlive` false-degraded coupling (design 19 + `node_status.go`)**:
   - Services marked `declared.critical = true` that transition to `state in ("stopped", "failed")` or `presence == "declared_missing"` feed a new `criticalServiceDegradations()` helper in `node_status.go` (using the same 10-minute freshness rule as `singBoxDegradation`).
   - Meanwhile, `singboxlive` should stop degrading a node if `/etc/sing-box/conf/` is empty AND `sing-box.service` is `disabled/inactive` (an intentionally retired proxy role), reserving `degraded` for `failed`, crash-looping (`NRestarts > 0`), or `inactive` while active configs exist.
2. **Design 22 expiry surface**:
   - `DiscoveredCert.NotAfter` joins machine renewals and token expiry in the operator's "what runs out" surface, with built-in 21-day warning and 7-day urgent thresholds pushed via `internal/notify`.
3. **Design 32 monitoring checks & Fleet mesh**:
   - When adding a TCP/HTTPS check or expanding Fleet mesh for a node that has no `sing-box` inbound (like `pulse-nano`, `pro-malibu`, or `aws-lightsail-forgejo`), the check target resolver can suggest discovered public endpoints (`nginx:443`, `caddy:443`, `dnsproxy:2096`) instead of failing or sticking to an obsolete proxy port.
4. **Console UI (design 23 chassis)**:
   - **Node sheet**: Adds a **Services** section showing running workloads grouped by category, listening exposure pills (`public` / `tailnet` / `loopback`), resolved local chain arrows (`sing-box:443 -> nginx:8443 notes.lichenfolio.com`), and cert expiry badges.
   - **Fleet Services view**: Single searchable table across all nodes with filters by category (`control-plane`, `web-proxy`, `workload`, `monitoring`, `tunnel`, `dns`, `proxy`), `workload_group` (e.g. `lichenfolio.com`), and `advisory`.

## Security, privacy, and failure modes

- **Zero secret ingestion**: Collectors never read `/proc/<pid>/environ`, `*.key`, `privkey.pem`, `.env`, `frps.toml` tokens/passwords, or `sing-box` UUIDs/private keys. Every parser uses an explicit field allowlist rather than shipping raw files.
- **No shell execution**: All subprocesses (`ss`, `systemctl`) invoke fixed binaries with argument slices via `guardreality.RunBoundedCommand` (no `sh -c`). Docker inspection talks directly to `/var/run/docker.sock` via HTTP GET (read-only).
- **Untrusted agent input**: `lattice-server` treats all `ServiceSnapshot` strings as untrusted display data, enforces strict UTF-8, length caps, enum allowlists (`proto`, `exposure`, `state`, `category`, `relation`), and never interpolates agent-reported paths or domains into shell commands or firewall rules.
- **Partial probe failure**: If Docker is absent or `nginx` is not installed, only that sub-collector skips silently; if an installed collector times out, `ProbeErrors` records the reason while the rest of the snapshot still ships.

## Delivery slices

| Slice | Scope | Acceptance criterion |
|---|---|---|
| **S1: SDK + Agent collector** | `lattice-sdk/model/services.go`, `lattice-node-agent/internal/servicediscover/` (`sockets`, `systemd`, `docker`, `web`, `forwarders`, `certs`, `linker`, `manifest`), delta hash + `POST /api/agent/services` | Unit tests cover fixtures from `pulse-nano`, `pro-malibu`, `eb-wee`, `cd-hs-sh`, and `aws-lightsail-forgejo`; `go test ./...` passes; dry-run CLI flag `-print-services` prints accurate redacted JSON on Linux |
| **S2: Server ingestion, bbolt store & API** | `state-hot.db` `node_services` bucket, `POST /api/agent/services`, `GET /api/services`, `/api/nodes/{id}/services`, `/api/services/certs`, `/api/services/drift`, cross-node `realm` target resolution | Server unit/HTTP tests verify validation, size caps, auth scopes, and cross-node edge linking; canary rollout on 3 nodes (`pulse-nano`, `eb-wee`, `aws-lightsail-forgejo`) shows all expected workloads |
| **S3: Console Services UI & Node sheet** | Design-23 compliant Fleet Services page + Node detail Services tab + cert expiry table + advisory badges | Dashboard build + browser check confirms `nezha-dashboard`, `bark-server`, `forgejo`, `caddy`, `nginx`, `frps`, `lattice-witness`, and `lichenfolio.com` sites render accurately with zero console errors |
| **S4: Lifecycle & monitoring hooks** | Design 22 cert-expiry notifications, opt-in `declared.critical` degradation in `node_status.go`, `singboxlive` retired-proxy fix, Design 32 check target suggestions | Simulated cert <21d triggers one deduplicated notification; intentionally retired `sing-box` with empty `conf/` no longer marks a node `degraded` |

## File-by-file checklist (implementation map)

- `lattice-sdk/model/services.go` and `services_test.go`: canonical types, enum validators, deterministic `SnapshotHash()`.
- `lattice-node-agent/internal/servicediscover/{collect,sockets,systemd,docker,web,forwarders,certs,linker,manifest}.go` + `*_test.go`.
- `lattice-node-agent/cmd/lattice-agent/main.go`: `LATTICE_SERVICE_DISCOVER` flag, `-print-services` dry-run mode, 60s delta loop step `stepServiceDiscover`.
- `lattice-server/internal/store/hot_services.go`: bbolt `node_services` CRUD.
- `lattice-server/internal/server/server_services.go` + `server_services_test.go`: ingest validation, cross-node edge linker, read endpoints.
- `lattice-server/internal/server/node_status.go`: opt-in `criticalServiceDegradations` and retired `sing-box` guard.
- `lattice-dashboard/src/pages/ServicesPage.tsx` and node sheet `NodeServicesTab.tsx`.
