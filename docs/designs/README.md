# Capability designs

One numbered design per capability. Each was written to be built from directly:
data model, API, agent work, config rendering, security, phasing, and a
file-by-file checklist. Designs 01 to 08 were produced on 2026-06-13 from a
study of reference panels (remnawave, pasarguard, s-ui, 3x-ui, Sub-Store,
nezha) together with the operator's own notes; the later ones were written as
the work reached them.

Read the status table before the design files. Several designs still carry the
status line they were written with, and in four cases that line is now wrong:
design-09 and design-10 say no code has been written, design-16 says it is a
specification, and all three shipped. The table is the authority on what is
built; the design file is the authority on how it was meant to work.

Status vocabulary: **shipped** means the capability is live and relied on;
**partial** means some phases landed and named phases are still open;
**superseded** means a later design replaced the approach; **accepted** means
the design was ratified but the build is not confirmed complete here;
**proposed** means it was never built.

| # | Design | Written | Status | Evidence |
|---|---|---|---|---|
| 01 | [Proxy cores and subscriptions](design-01-proxy-cores-and-subscriptions.md) | 2026-06-13 | partial, then moved into a plugin | iter-039 to iter-055 landed the core provider; ownership since moved to `lattice-plugin-vpn-core` by design-12 and design-14 |
| 02 | [Self-hosted DNS](design-02-self-host-dns.md) | 2026-06-13 | partial | iter-033 to iter-038; a real Linux-node end-to-end run for CoreDNS apply plus Cloudflare publish is still open |
| 03 | [Log ingestion and query](design-03-log-ingestion.md) | 2026-06-13 | shipped, MVP | iter-056, bounded `logs.db` and the dashboard Logs panel |
| 04 | [Machine inventory and cost](design-04-machine-inventory-and-cost.md) | 2026-06-13 | shipped, MVP | iter-017 (`HostFacts`) and iter-018 (`MachineProfile`, renewal reminders) |
| 05 | [Network ACL and geo map](design-05-network-acl-and-map.md) | 2026-06-14 | partial | iter-019 to iter-032; bulk geo import and map overlays are open |
| 06 | [Geo-routing for a shared apex](design-06-cf-dns-geo-routing.md) | 2026-06-15 | partial | iter-057 shipped configure and preview; apply, NS delegation, and the re-render trigger are open |
| 07 | [Agent lifecycle updates](design-07-agent-lifecycle-updates.md) | 2026-06-15 | shipped, MVP | iter-058; signed release-channel resolution is open |
| 08 | [Real plugin runners](design-08-real-plugin-runners.md) | 2026-06-15 | partial by design | `noop` remains the default; an opt-in system runner exists behind `LATTICE_PLUGIN_RUNTIME_DIR` (see `../tutorials/docker-server.md`); the wasm tier stays unbuilt by doctrine |
| 09 | [vpn-core and Sub-Store plugins](design-09-vpn-core-and-substore-plugins.md) | 2026-06-15 | superseded by 12 and 14 | its own header still says no code was written; vpn-core has been a production plugin since 2026-06-29 |
| 10 | [Plugin dashboard and interface contract](design-10-plugin-dashboard-and-interface-contract.md) | 2026-06-29 | superseded | the declarative builtin-view model it specifies was replaced by signed v2 bundles with sandboxed iframe UIs (`../archive/superpowers/specs/2026-07-13-self-contained-plugin-bundles-design.md`) |
| 11 | [VPN Manage migration review](design-11-vpn-manage-plugin-migration-review.md) | 2026-07-02 | shipped | migration executed as reviewed |
| 12 | [vpn-core lines, users, usage](design-12-vpn-core-lines-users-usage.md) | 2026-06-29 | shipped and deployed | verified end to end on the production hub the same day |
| 13 | [WireGuard and NetGuard plugins](design-13-wireguard-and-netguard-plugins.md) | 2026-07-08 | partial | G1 and G2 landed iter-068 and iter-069, W1 and W2 landed iter-070; G3 reality and drift, G4 dashboard, and W1b are open |
| 14 | [Plugin-owned vpn-core control](design-14-plugin-owned-vpn-core-control.md) | 2026-07-13 | accepted, and in effect | the plugin owns its own pages in production today |
| 15 | [line_uuid, per-line users, chain recognition, Sub-Store](design-15-line-uuid-users-chain-substore.md) | 2026-07-17 | accepted, contract shipped | `../contracts/lattice-singbox-metadata-v2.schema.json` and its fixtures |
| 16 | [Sub-Store native subscription platform](design-16-substore-native-subscription-platform.md) | 2026-08-05 | shipped; status line never updated | the platform runs in `lattice-plugin-sub-store` in production; its implementation plan is archived at `../archive/plans/2026-08-05-design-16-sub1-implementation.md` with every checkbox still unticked, which is a record-keeping failure, not a build failure |
| 17 | [Managed line overlay](design-17-managed-line-overlay.md) | 2026-08-12 | partial | S1 and S2 landed server-side on 2026-08-12 |
| 18 | [Fleet line database](design-18-fleet-line-database.md) | 2026-08-12 | proposed | no later document records it landing |
| 18 | [Reviewed line-chain builder](design-18-line-chain-builder.md) | 2026-08-13 | shipped, alpha | `../tutorials/operator-guide.md` section 15 |
| 19 | [sing-box service liveness](design-19-singbox-service-liveness.md) | 2026-09-01 | accepted, not built | the process-level liveness gap it closes is an open axiom-2 item in the program log |
| 20 | [SSH attack detection and alerting](design-20-ssh-attack-detection.md) | 2026-08 | accepted, not built | SSH Guard has shipped, which was the precondition; the detector itself is still a design. The file is Chinese because that is how it was written |
| 21 | [Astra as the phone approval device](design-21-astra-approval-device.md) | 2026-09-09 | proposed, parked | code on unmerged pushed branches in lattice-server, lattice-dashboard and Astra (listed in the file's status line) |
| 22 | [Layered surfaces, and telling the operator what runs out](design-22-layered-surfaces-and-expiry.md) | 2026-09-29 | accepted, build in progress | slices A to D in its delivery table; the program log records each release |
| 23 | [One chassis for every page](design-23-console-chassis-and-adoption.md) | 2026-09-30 | accepted, build in progress | wave 1 (chassis, defects, server reads, three plugins) first; waves 2 and 3 follow its delivery table |
| 24 | [Plugin page chassis](design-24-plugin-page-chassis.md) | 2026-09-04 | shipped | plugin-bridge `src/chassis` (4e2fc19); NetGuard, WireGuard and Sub-Store adopted it in design 23 wave 1, vpn-core follows in wave 3 |
| 25 | [NetGuard security groups](design-25-netguard-security-groups.md) | 2026-09-05 | proposed | not built; its lockout-lint finding is fixed separately |
| 26 | [Evidence retention, selective collection and an encrypted archive](design-26-evidence-retention.md) | 2026-10-04 | accepted 2026-10-05 | R1 built (a118, agent 0.3.10-alpha.4); R0 and R2 to R4 not built; the log-storage decision `PROGRAM.md` KI-10 waits on |
| 27 | [Outbound probe](design-27-outbound-probe.md) | 2026-10-08 | accepted, P0 and P1 shipped | lattice-probe beside lattice-server since alpha-0.2.2a122, the vpn-core Probe layer in 0.11.0-alpha.4; saved targets amended 2026-10-16, in review; P2 (Lines-row tests and history) and P3 (node vantage) not built |
| 28 | [Native Sub-Store](design-28-native-substore.md) | 2026-10-08 | accepted, S0 landed server side | S0 server work on lattice-server integration with its scope recorded under "S0 scope as landed"; S1 to S6 follow its slice list; the program log records each release |
| 29 | [Monitoring paths](design-29-monitoring-paths.md) | 2026-10-16 | shipped in part | operator-defined checks between nodes, an opt-in authenticated agent beacon, a week of five-minute history; M1 to M3 shipped; M4 is the Monitoring section of `../architecture.md` and `../tutorials/monitoring.md`; the program log records each release |
| 30 | [Plugin process isolation](design-30-plugin-process-isolation.md) | 2026-10-16 | proposed 2026-10-16, revised the same day after architecture and security review | a per-plugin uid under the plugin runner so a compromised signed plugin cannot read `master.key`, the state tree, the audit WAL or the probe socket, nor signal the server; closes `PROGRAM.md` KI-22; slices S1 to S3 not built |
| 31 | [Agent binary distribution](design-31-agent-binary-distribution.md) | 2026-10-17 | proposed 2026-10-17, revised the same day after architecture and security review | per-source download summary and a speed cutoff, compressed transfer, and prefetch outside the update task first; then ordered sources with a reviewed mirror registry, a global mirror on Cloudflare R2 and install from the same sources; a mainland copy only if a measurement justifies it; S1 (resumable download, lattice-server #204) shipped 2026-10-17; S2 and S3 (source walk with cutoff, compressed transfer, lattice-server #205) built, as-built section added; S4 to S7 not built |
| 32 | [Network and monitoring console](design-32-network-and-monitoring-console.md) | 2026-10-24 | accepted 2026-10-24 after review, shipped in part (S0 to S3a; S3b, S4 and S5 not started) | one object per concept: a check with source and target sets expanded into managed monitors that pause rather than delete when a target leaves (the path set shown as the built-in Fleet mesh check), Topology absorbing Paths with one search and the path sheet in place, networking named by direction (inbound firewall, outbound policy, WireGuard mesh) with a per-node effective view, node groups as the hub with Used by, one target selector, Nodes list traffic, and the defects fixed first; slices S0 to S5, S0 and S1 in progress |
| 33 | [Non-intrusive service and workload auto-discovery](design-33-service-autodiscovery.md) | 2026-11-24 | superseded: storage and SDK placement by design 34, the discovery plan by design 35 | three-layer read-only discovery in `lattice-node-agent` (`ss` + `/proc` + `systemctl` + Docker UNIX socket + `nginx`/`caddy`/`realm`/`frps`/`dnsproxy` parsers + x509 cert expiry, deterministic classifier and local edge linker, optional `/etc/lattice/services.d/*.json` and Docker label overlay); storage and wire transport redirect to design 34's `model.FactBatch` and `graph.db` |
| 34 | [Slim sovereign microkernel, universal fact graph, and low-intrusion observability](design-34-microkernel-fact-graph.md) | 2026-12-01 | draft, Waves 1 to 3 built, Wave 4 planned | Strategy C overhaul: monolith ratchet test (`server.go`), rebuildable WAL SQLite `graph.db` (`internal/graph`) with closed relations, strict fact-key allowlist, TTL-to-unknown enforcement, drift query, and multi-currency `cost_line`; cadence-aware agent collectors (`internal/collect`: `kernelnet`, `sockmem`, shared `CommandCache`, `-print-facts`); dashboard AbortSignal-safe GET dedupe; non-singbox inventory decoupling; arch-aware `.claude/ops/switch.sh` |
| 35 | [The service ledger](design-35-service-ledger.md) | 2026-12-22 | S1 live, S2 to S8 not built | every process, port and certificate on a scanned node belongs to a named service or is counted as unexplained; identity from systemd and cgroup v2 instead of process names, incidents that name what depends on them, signed snapshots as intent, trial deploys that systemd reverts by itself, one Services page; slices S1 to S8 plus the map, from a survey of 43 nodes and a design round with four models |

Two different designs carry the number 18. That was a mistake and it is left in
place because both filenames are cited elsewhere; distinguish them by their
slug, not their number. Number 21 is the Astra approval-device proposal, whose design is in this folder while its code waits on unmerged branches. The next unused number is 36.

## Shared architecture

These hold across every design in the table.

Core server-owned providers are not third-party plugins. They hold bearer
secrets and drive the plan, approve, apply flow that the plugin broker
deliberately does not expose, which is the same reasoning that keeps `ddns` and
`notify` in core. The plugin runtime exists for extensions, not for the crown
jewels.

Reuse before inventing. `internal/ddns` is the only Cloudflare client,
`internal/notify` the only reminder and alert path, `internal/network/nft` the
only firewall renderer, `internal/outbound` the SSRF guard, and
`internal/store/crypto.go` the encryption boundary every new secret field goes
through. New code joins those rather than adding a parallel one.

The constraints are pure Go with zero CGo, an ADR for every new dependency,
fail-closed defaults, audit for everything, and a dashboard that stays under a
strict CSP.

## Cross-cutting dependencies

The node's firewall is one server-rendered `inet lattice_guard` table. Both the
DNS port from design-02 and the per-node ACLs from design-05 fold into that
same render. Since iter-019 each node has a persisted `model.NFTInputs` record
exposed by `/api/network/nft/inputs`, and anything touching the firewall
composes into that record instead of introducing a second table.

The auto-detected `HostFacts` from design-04 and the operator-owned `NodeGeo`
records feed the map in design-05. Geo data stays operator-owned; the fleet map
does not trust an agent-reported location.

High-volume stores want the record-level bbolt backend rather than whole-file
JSON rewrites. Design-03 shipped its own bounded store first, which is the
pattern to follow when the shared backend is not ready.

## Where the build order lives

Not here. The program in leverage order is `../PRODUCT-VISION.md` section 5,
and what is actually in flight is in the operator's program log at the
workspace root. The build order this file used to recommend was written in June
2026 and had gone stale in every line.
