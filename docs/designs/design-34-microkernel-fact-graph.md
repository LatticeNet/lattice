# Design 34: Slim Sovereign Microkernel, Universal Fact Graph, and Low-Intrusion Observability

- **Status:** Draft (Waves 1, 2, and 3 implemented; Waves 1-2 merged to `integration`, Wave 3 on `feature/20261201_architecture-wave3`)
- **Date:** 2026-12-01
- **Scope:** `lattice`, `lattice-sdk`, `lattice-server`, `lattice-node-agent`, `lattice-dashboard`, `lattice-plugin-*`, `lattice-probe`
- **Supersedes (storage and SDK placement only):** Design 33 storage placement (`state-hot.db` bucket) and `lattice-sdk/model/services.go` domain struct placement

## 1. Context and problem statement

Lattice evolved rapidly into a working sovereign control plane managing 33 diverse hosts across personal isolation tiers, company relay-to-exit topologies (nginx dual-path frontends, Xray XHTTP, sing-box Hysteria2 port-hopping, VDS and NAT exits), and AWS data nodes. An evidence-based codebase audit across all repositories surfaced five structural bottlenecks that limit freedom and raise maintenance cost:

1. **Core monolith gravity:** `lattice-server/internal/server/server.go` reached 11,222 lines with 167 flat `Server` fields and 269 routes, while 45% of `internal/server` (92 files, ~44.6k non-test LoC) is domain logic leaked from proxy, subscription, netguard, wireguard, tunnel, and DNS concerns.
2. **Rigid per-domain schemas:** `lattice-sdk/model/` grew to 12,723 LoC with ~4,500 lines of sing-box and Sub-Store structs that force agent recompiles, yet there is no generic home for non-sing-box services, TLS certificates, domain boundaries, cloud token metadata, AWS security groups, or multi-currency spend.
3. **Workload-coupled agent loop:** 41.7% of `lattice-node-agent` is hardcoded sing-box logic. Its serial 10-second ticker runs heavy commands (`ss` twice per tick, `sb list/inspect`, `guardreality`) with no per-collector cadence or hash suppression, and `agentCoreSteps` treated sing-box inventory as core node liveness.
4. **Plugin ceremony without isolation:** Three of four plugins (`vpn-core`, `netguard`, `wireguard`) are 121-150 LoC signed Go shells with 100% `backing: "core"` methods. Meanwhile, `sub-store` is a real 60k-LoC Go engine whose manifest drifted from server code and whose bind/template gate drops `mport` and XHTTP `extra` options.
5. **Client and ops friction:** `lattice-dashboard`'s `src/lib/api/client.ts` bypassed GET deduplication and short caching whenever an `AbortSignal` was passed (disabling it for all 121 `useAsyncData` callers). `.claude/ops/` accumulated 28 cloned per-release quadruples with hardcoded `amd64` and `hkg` checks that abort on the arm64 `lcp` control plane.

## 2. Architecture decision: Strategy C (Slim Microkernel + Rebuildable Fact Graph + Thin Domain Compilers)

We evaluated three strategies:

- **Option A (pure in-place cleanup):** moving files inside the monolith yields no asset, relation, drift, or cost model.
- **Option B (standalone sidecar graph service):** duplicates authentication, RBAC, audit WAL, and approval hashing across processes, creating two competing truths and a new failure point.
- **Option C (chosen):** keep one sovereign control-plane binary, freeze the monolith under a ratchet test, introduce an in-process rebuildable SQLite fact-graph projection (`internal/graph`, `graph.db`), and progressively extract domain engines into `internal/domains/<name>` behind a registration interface.

### Freeze and extraction rules

- **Kernel (keep and harden):** identity/auth/RBAC, plan-approve-apply with hash binding, audit WAL, agent transport and task leases, plugin host, and the universal fact-graph projection.
- **Frozen under CI ratchet (`TestServerMonolithRatchet`):** `server.go` line count, `Server` struct field count, `state.json` top-level collections, `state-hot.db` buckets, and domain-specific structs in `lattice-sdk/model`.
- **Single write truth:** existing authoritative stores (`state.json`, approved plans) remain the sole write authority for intent. `graph.db` is strictly a rebuildable read projection fed by state projections, approved-plan declarations, and agent/import observations.

## 3. Universal minimal core model (`internal/graph`, `graph.db`)

Core never switches on `Entity.Kind`. Kinds are open lowercase identifiers; relations come from a closed 12-verb vocabulary (`runs_on`, `listens_on`, `proxies_to`, `forwards_to`, `hop_of`, `secured_by`, `terminates_tls`, `resolves_to`, `authenticates_with`, `billed_by`, `member_of`, `grants`) so traversal stays generic.

Four tables live in WAL-mode SQLite (`modernc.org/sqlite`, already a server dependency):

1. `entity (id, source, kind, name, scope, labels_json, declared, origin, observed_at, expires_at)`
2. `edge (from_id, rel, to_id, seq, source, attrs_json, origin, observed_at, expires_at)`
3. `fact_current (entity, fact_key, origin, source, value_json, observed_at, expires_at)`
4. `cost_line (entity, period, currency, basis, source, amount_minor, updated_at)`

Plus `collector_state (source, node_id, collector, schema_ver, last_hash, observed_at, expires_at)` for delta-hash ingestion.

### Invariants

- **Strict key allowlist (`AllowedFactKeys`):** every fact key must be registered. Unregistered keys and relations fail closed with HTTP 400. Secrets never enter `graph.db`; credentials and cloud tokens appear only as reference IDs, scopes, fingerprints, and expiry timestamps.
- **Unknown over false green:** any observed fact past `expires_at` returns `status: "unknown"` with `value` omitted.
- **Drift is a query, not a table:** `QueryDrift` joins declared facts (`origin = 'declared'`) against observed facts (`origin = 'observed'`) on `(entity, fact_key)` and reports `missing_observed`, `expired`, or `mismatch`.
- **No implicit FX:** `cost_line` stores minor currency units alongside explicit `currency` (`CNY`, `USD`) and `basis` (`invoice`, `estimate`, `declared`).

Design 33's non-sing-box service, nginx, xray, realm, dnsproxy, docker, and certificate discovery emits directly into `model.FactBatch` (`POST /api/agent/facts`) rather than adding Go structs to `lattice-sdk/model` or buckets to `state-hot.db`.

## 4. Low-intrusion observability contract

### Agent scheduler and command cache (`internal/collect`)

- Each collector declares its own `Cadence()` and `TTL()` and can be disabled per node via `-disable-collectors` / `LATTICE_DISABLE_COLLECTORS` (honoring node-side vetoes).
- A per-cycle `CommandCache` deduplicates identical read-only commands (`ss -tunlpmH`, `nft -j list ruleset`) across collectors in one tick.
- Each collector computes a canonical SHA-256 over sorted entities, edges, and facts. Unchanged snapshots suppress full uploads; optional `hash_only: true` keepalives refresh TTLs, and every 30 minutes (or on server `needs_full: true` ack) the agent resends the full snapshot.
- Initial collectors:
  - `kernelnet` (10s cadence): parses `/proc/net/snmp` (`Udp.InErrors`, `Udp.RcvbufErrors`, `Udp.SndbufErrors`, `Tcp.RetransSegs`) and `/proc/net/netstat` (`TcpExt.ListenOverflows`, `TcpExt.ListenDrops`).
  - `sockmem` (60s cadence): parses `ss -tunlpmH` listener tuples together with `skmem:(rb...,tb...,d...)` kernel receive/send buffers and drop counts.
- Dry-run inspection: `lattice-agent -print-facts` executes enabled collectors locally and prints the JSON batches to stdout without talking to a server.

### Security boundaries

- Processes are identified by `comm` and `exe` only; collectors never read `/proc/*/environ` and never capture arbitrary `cmdline` arguments where secrets live.
- Docker observation (when added in Wave 2) is opt-in per node (`-disable-collectors docker`), GET-only over Unix socket, restricted to `/version` and `/containers/json` (never `/containers/{id}/json` which exposes container `Env`).
- Certificate observation (Wave 2) performs local TLS handshakes against configured SNIs and never reads private key files.

### Five-segment causal attribution (Wave 2 target)

Proxy lines are modeled as ordered `hop_of` edges (`client -> relay_nginx -> relay_proxy -> relay_to_exit -> exit_to_target`). Evidence combines passive host facts (`kernel.net_counters`, `socket.skmem`, `service.state`), upstream-to-downstream segment monitors, and `lattice-probe` prefix probes. Attribution blames the first segment failing while its predecessor passes; any segment lacking fresh facts reports `unknown`.

## 5. Plugin boundaries, Sub-Store, and line modeling (Waves 2-3)

1. **Shell plugins (`vpn-core`, `netguard`, `wireguard`):** move core handlers into `internal/domains/<name>` behind a single registration interface; eliminate unnecessary signed Go shell binaries when all services are `backing: "core"`. Out-of-process extraction waits for per-plugin UID isolation (Design 30 / KI-22).
2. **Manifest contract as single source:** add a contract-check test or `-print-plugin-contract` check comparing core's registered methods against each plugin's `manifest.json` so drift (`shares`, `bind_selection`, `reveal_entry`) fails CI immediately.
3. **Multi-slot listeners and opaque transport options:** model nginx port 80/8880 convergence as one `listener` with path-labelled `proxies_to` edges and Hy2 port-hopping as a range slot; keep per-user isolation on per-user credentials, never per-user ports. In Wave 2, lift `mport` and allowlisted XHTTP `extra` support across `line_client_templates.go` and `substore_bind.go` together with golden tests.
4. **Declarative profile compilation:** replace hand-mirrored client JS generators in `setup-vpn` with declarative profile specs compiled by `lattice-plugin-sub-store` and verified against golden outputs in `lattice-substore-conformance`.

## 6. Wave 1 deliverables (implemented on `feature/20261201_architecture-wave1`)

1. **`lattice-dashboard` (`src/lib/api/client.ts`):** GET deduplication and short cache now operate regardless of `AbortSignal`; shared requests own an internal `AbortController`, aborting only when the last waiter leaves, and mutations invalidate cache and prevent stale pre-mutation in-flight GETs from poisoning cache. Covered by `src/lib/__tests__/client.test.ts`.
2. **`lattice-node-agent` (`internal/singboxdiscover`) + `lattice-server` (`internal/server/agent_health.go`):** removed `AgentStepInventory` from `agentCoreSteps`; absent `sb` binary (`exec.ErrNotFound` / `os.ErrNotExist`) reports inventory `status: "absent"` with `nil` error while genuine discovery failures still surface errors.
3. **`lattice-sdk` (`model/graph.go`) + `lattice-node-agent` (`internal/collect`, `-print-facts`):** generic `FactBatch` wire contract, cadence-aware `Scheduler`, per-cycle `CommandCache`, canonical hashing, `kernelnet` and `sockmem` collectors.
4. **`lattice-server` (`internal/graph`, `internal/server/server_graph.go`, `architecture_ratchet_test.go`):** WAL-mode SQLite `graph.db` store, strict fact-key and relation allowlists, hash-skip ingest, TTL-to-unknown enforcement, drift calculation, `cost_line` table, `/api/agent/facts` + `/api/graph/{entities,edges,facts,drift}`, node state projector, and `TestServerMonolithRatchet`.
5. **`.claude/ops/switch.sh`:** parameterized host-architecture-aware switch script deriving expected arch from `docker info`, passing on arm64 (`lcp`) and amd64 while refusing mismatched images.

## 7. Wave 2 deliverables (implemented on branch)

1. **Low-intrusion host discovery collectors (`lattice-node-agent/internal/collect` + `cmd/lattice-agent/facts.go`):**
   - `ServiceCollector`: correlates shared `ss -tunlpmH` listeners (reusing the per-cycle `CommandCache` with `SockMemCollector`) with safe `/proc/<pid>/{comm,exe}` identity only (never `cmdline`/`environ`) and passive nginx (`proxy_pass`/`grpc_pass`) plus realm (`listen`/`remote`) parsers to emit node-scoped `service` entities and `proxies_to` / `forwards_to` edges.
   - `CertCollector`: runs local TLS handshakes against `-cert-targets` (`host:port@sni`) to record expiry, SANs, and SHA-256 fingerprints (`tls.cert`, `tls.not_after`, `tls.fingerprint`) without ever opening private key files.
   - `DockerCollector`: read-only Unix-socket `GET /containers/json?all=1` (never `inspect`), forwarding only `org.latticenet.service.*` labels and treating absent `/var/run/docker.sock` as an empty clean batch.
   - Wired opt-in `-report-facts` (`LATTICE_REPORT_FACTS=1`) posting to `/api/agent/facts` with hash-only TTL keepalives and `needs_full` recovery.
2. **Hysteria2 port-hopping (`mport`) and VLESS XHTTP allowlisted framing (`extra`) (`lattice-server`):**
   - `line_client_templates.go` admits validated `hysteria2` `mport` port-hopping specs and canonicalized `vless` XHTTP framing/padding/`xmux` `extra` JSON while failing closed on `downloadSettings`, invalid ranges, or arbitrary headers.
   - `substore_bind.go` and `substore_bind_options.go` validate ports inside the template's `mport` range, require exact `ports` string equality, and admit framing-only `xhttp-opts` keys plus `reuse-settings` while keeping `download-settings` refused.
3. **Plugin manifest single-source contract (`lattice-server`):**
   - `plugin_contract.go`, `plugin_contract_test.go`, and `lattice-server -print-plugin-contract <id|all>` expose core's registered RPC methods as the single source of truth and diff against plugin `manifest.json` files. Verified zero drift on `vpn-core`, `netguard`, and `wireguard`; explicitly surfaces pre-signing drift on `sub-store`.
4. **First extracted builtin domain module (`lattice-server/internal/domains/wireguard`):**
   - Moved `latticenet.wireguard/networks` RPC orchestration into `internal/domains/wireguard` behind a narrow `Host` interface without importing `internal/server`, enforced by `TestDomainImportBoundary`.
5. **Multi-hop per-segment probe attribution (`lattice-probe`):**
   - Added opt-in `Request.Segments`, `Result.Segments` (`SegmentResult{Seq, Tag, Type, Address, Network, Status, ConnectMS, Error}`), and health capability `"segments"`. When an end-to-end chain fails, `engine` probes each hop prefix sequentially with bounded target checks so early-data proxies (such as Shadowsocks) accurately pinpoint the exact failing hop while leaving downstream hops `unknown`.

## 8. Wave 3 deliverables (implemented on `feature/20261201_architecture-wave3`)

1. **Remaining core-backed shell plugin orchestration extracted (`lattice-server/internal/domains/{netguard,vpncore}`):**
   - Extracted `latticenet.netguard/firewall` RPC dispatch, overview composition, and review/reality query translation into `internal/domains/netguard` behind a narrow `Host` interface.
   - Extracted `latticenet.vpn-core`'s 9-service canonical catalog and registration into `internal/domains/vpncore`, completing all three core-backed shell plugin domain modules (`wireguard`, `netguard`, `vpncore`) under `TestDomainImportBoundary`.
2. **Graph cost and summary read endpoints (`lattice-server/internal/graph`):**
   - Added `QueryCostLines`, `Summary` (entity counts by kind, edge count, fresh vs unknown facts, drift count, and multi-currency cost totals without implicit FX), `GET /api/graph/costs`, and `GET /api/graph/summary`.
3. **Console Asset Graph view (`lattice-dashboard`):**
   - Added `api.graph` client namespace and types (`src/lib/api/{index,types}.ts`), pure view model (`src/views/fleet/graphModel.ts` + unit tests in `test:navigation`), and `src/views/fleet/GraphView.vue` wired at `/graph` under Fleet navigation with EN and ZH-CN locales (`entities`, `edges`, `drift`, and multi-currency `costs` tabs).
4. **Declarative Sub-Store profile spec and golden lock (`setup-vpn/substore-configs`):**
   - Added `profiles.spec.json` capturing all 15 active client profiles across 5 platforms and 5 audiences, `verify-profile-spec.mjs` enforcing 1:1 parity against disk scripts, `sync-to-substore.py`, and audience isolation invariants, plus `profiles.goldens.json` locking baseline fingerprints prior to progressive Go compilation.

## 9. Non-goals and traps explicitly refused

- **No second write truth:** existing `state.json` collections are not migrated into `graph.db` in Waves 1-2.
- **No per-kind SDK structs:** core never adds Go structs or switches per asset kind.
- **No privileged scraping:** no `cmdline`/`environ` scraping, no Docker `inspect`, no raw config uploads.
- **No premature process splitting or automation DSL:** package boundaries first; automation templates wait until three concrete hand-written plan compilers exist.
