# Design 35: the service ledger

Status: approved 2026-12-22. S1 is built and live on every Linux node since the same day (first server `v0.3.1-alpha.9`, first agent `v0.3.13-alpha.2`). S2 is live since 2026-12-23 (first server `v0.3.1-alpha.12`, first agent `v0.3.13-alpha.4`). S3 to S8 are not built.
Builds on design 34 (fact graph, collectors, microkernel). Replaces design 33 as the plan for service discovery, and takes over design 34 section 9.1 (certificate patrol) as part of slice S2.
Code references are to `lattice-server` `28d782d`, `lattice-node-agent` `1882a9f` and `lattice-dashboard` `fda310c`.

## 1. The idea

Lattice keeps a ledger of the fleet, and the books have to balance.

On every node it scans, each process, port and certificate belongs to a named service, or it is counted as unexplained. Hostnames point at a service or at something outside. Bills belong to a machine. Four kinds of imbalance are possible, and an operator wants to know about each:

| Imbalance | Example | What it usually means |
|---|---|---|
| Running, owned by nothing | a process started from a login shell months ago | forgotten, or needs a unit |
| Owned by a record, not running | a declared service with no process | it broke, or the record is stale |
| A resource nobody uses | a certificate that still renews for a line removed long ago | delete it |
| Applied by Lattice, no longer in effect | a firewall table another tool wiped | a protection is gone |

This works because on cgroup v2 the kernel puts every process in exactly one cgroup. In a survey of 43 Linux nodes, all 1,537 user processes were in a systemd service (1,193), a container (72) or a login or desktop session (272). A tool that starts from ports or from Docker has no such total to check itself against.

The claim has limits, and the product states them. A scan sees what is running at that moment, so a process that lives a few seconds can be missed. A cgroup says which unit owns a process, not what the process is for. Each source (system units, user units, containers, loose processes) reports its own coverage and age, and a source that failed makes its rows `unknown`.

Everything else follows from the ledger. Discovery fills it, incidents report where it does not balance, a deployment is an entry that observation has to confirm, and an AI agent reads and proposes against the same entries a person does.

## 2. What the survey found

Measured 2026-12-22 with a read-only task on the 43 Linux nodes of one real fleet: small VPSes on many providers, a few larger cloud machines, home machines.

**The current collector sees half.** 179 locally installed systemd services were running. 86 are in the graph (48%). The collector starts from listening sockets (`collect/services.go:414`), so a service that only dials out does not exist for it. That includes the Lattice agent on every node.

**It merges what it sees.** Identity is the process name (`services.go:457`), which the kernel cuts at 15 characters. 14 services share an entity with another service.

**Nothing downstream uses it.** The node page lists hand-registered `WorkloadUnit` records only, and some of those name a port the service does not listen on. Adopting a service writes `last_applied_at` although nothing was applied (`server_sovereign_v31.go:605`), and every discovered service is reported as `"running"` by a constant (`:501`).

**Drift is always zero, for three separate reasons.** Declared workloads are projected as `workload:<id>` while the agent reports `service:<node>/<name>`, and the drift query joins on equal ids. `UpsertDeclaredFact` has no caller outside tests. Four of the six fact keys the server projects are missing from its own allowlist and are dropped without an error (`graph/store.go:745`): `workload.state`, `database.engine`, `edge.ingress_mode`, `net.ipv4_class`.

**Three things look finished and are not.** `ChangeSet` can be proposed and approved, but nothing executes an approved one. The Caddy and Quadlet compilers have no caller. `auth_policy: passkey_session` on a published route produces two response headers and no authentication (`cloudservices/compiler.go:245`).

**Alerts point the wrong way.** Services retired on purpose stayed open as critical incidents. Failed units and crash loops with six-digit restart counts raised nothing, and neither did a protection that had stopped being in effect.

**The nodes are small.** 13 of 43 have 1 GB of memory or less, 8 have less than 512 MB, the smallest has 174 MB. The agent uses 25 MB of anonymous memory at the median (9 to 47). The k3s documentation asks for 512 MB for an agent and measures 275 MB idle.

## 3. Decisions

Four models designed this independently from the same evidence: one on the domain model, one on the node side, one on the product, one arguing against building. They then reviewed the merged draft, and all four refused it as written. Section 13 lists what changed.

| # | Decision | Agreement |
|---|---|---|
| D1 | A service is identified by its supervisor's own name on its node. PID, port and image are facts about it. | 4/4 |
| D2 | systemd and cgroup v2 are the roster. Sockets and Docker add to it. | 4/4 |
| D3 | The node reports a fixed set of fields. A catalogue file on the server gives a service its name, category and icon, so a new daemon needs no agent release. | 4/4 |
| D4 | systemd runs what Lattice deploys. Compose stacks are shown and left to their owner. Quadlet is dropped: no node has podman. | 4/4 |
| D5 | Lattice ranks nodes for a placement and the operator picks. No automatic scheduling and no automatic failover. | 4/4 |
| D6 | Idle capacity is shown and offered as a placement. Lattice builds no job queue. | 3/4 |
| D7 | Intent stays in the encrypted state. The graph stays rebuildable. Declared values are snapshots of something observed, never typed. | 4/4 |
| D8 | Publishing a hostname is one reviewed plan. Lattice never edits a DNS record, an nginx file or a proxy config it did not create. | 4/4 |
| D9 | An AI agent reads what it is scoped to and proposes plans. A person approves. | 4/4, one wants more |
| D10 | One Services page replaces the discovered, registered and adopted views. The parts in section 10 are deleted. | 4/4 |

### Where they disagreed

**Idle capacity (D6).** Two wanted a small batch runner, one a template that starts a worker, one only an offer to a runtime that already exists. The last is chosen. A second job queue would duplicate the scheduling, leases and retries that a runtime such as CurvTrail already has. A separate slice for guests was cut in review: a guest worker is an ordinary S6 deployment with limits.

**What an agent may do alone (D9).** One proposal gives an agent a standing grant to restart or trial-deploy a named service, since a failed trial reverts by itself. Deferred until S6 has a record of trials that reverted correctly.

**Where incidents live.** One proposal adds an incident store. The server already has one (`internal/server/incidents.go`) with flap damping, maintenance windows, quiet hours, escalation and an outbox. S2 extends it.

**Whether to build a deployer at all.** The opposing case: use Komodo for containers and keep Lattice for observation. It is right about containers, so Lattice does not compete there. It does not cover the rest: 22 of the 43 nodes have no Docker, and most of what runs is native daemons. S6 is therefore narrow, late, and has a condition under which it is cancelled.

### Why not k3s, Nomad or uncloud

Kubernetes offers placement independence. This kind of fleet does not want that: where a service runs depends on its egress address, its region, which side of a national firewall it is on, and what the machine costs. The rest is weight: eight nodes are below the k3s agent minimum, and it assumes that nodes and the API server reach each other reliably, which NAT and intercontinental links do not give.

Nomad is smaller, but it brings a second source of truth for identity and audit, and its licence is not open source. If Lattice ever needs a real scheduler, adopting Nomad beats writing one. uncloud is the closest in spirit, and it manages Docker hosts only.

## 4. Model

### Identity

```
service:<node>/systemd/<unit>             dnsproxy.service, worker@2.service
service:<node>/systemd-user/<uid>/<unit>
service:<node>/compose/<project>/<service>   replicas are one service with a count
service:<node>/container/<name>           a container outside any compose project
service:<node>/process/<uid>/<exe>        a loose process: same user and executable, with a count
```

The existing encoder lowercases and maps `@` to `_` (`services.go:658`), which would merge `foo@a` with `foo_a`. The new rule keeps every character the grammar allows (`graph/store.go:124`). When a character has to be replaced, or the id is over 192 bytes, it ends in ten hex digits of the real key's sha256. The real name stays in `name`. One bad id rejects a whole batch, so a unit with a backslash in its name is a test case.

A rename is a new service. The old one is retired and the new one signed.

### Entities and relations

`node` and `listener` exist. `service` changes its ids and absorbs `container`. New kinds, written by the server: `domain`, `account` (a provider or cloud account) and `external` (a forward target outside the node).

The closed relation list needs no addition. `listens_on`, `secured_by`, `resolves_to`, `billed_by` and `member_of` are registered and never written today. One object is then a walk: service to listener to certificate and hostname, service to node to security group, account and cost.

A certificate is a lineage on a node, `cert:<node>/lineage/<name>`, read from its public file. Today the key is the fingerprint, so every renewal creates a new certificate with no past. It counts as served when a local TLS handshake with one of its names returns its fingerprint.

### Facts

| Key | Content | Compared for drift |
|---|---|---|
| `service.spec` | supervisor, unit file origin, enabled, executable name or image | yes |
| `service.listen` | sorted list with ranges, `tcp/127.0.0.1:7001`, `tcp/127.0.0.1:20000-20999` | yes |
| `service.state` | active, sub, result, exit status, restarts, since | no |
| `tls.renewal` | authenticator, last result, next due | no |

Two rules keep `service.listen` usable. Ports are written as ranges: four nodes run a proxy pool holding 777 to 1,073 listening ports, and as a plain list that exceeds the 16 KB fact limit and rejects the batch. UDP sockets in the node's ephemeral range are left out unless the catalogue names them, because `ss` lists a proxy's outbound UDP sockets as listeners and they change on every scan.

CPU, memory and I/O samples do not go into the graph. Any changed byte changes a batch's hash and makes the server rewrite that collector's rows. They go to the existing metrics store as 5-minute points, and the `kernelnet` counters, which change every 10 seconds, move with them.

The server stamps facts with its own clock on arrival (`graph/store.go:526`). Batches gain a capture time, and an older batch never replaces a newer one.

### Two axes, derived on read

*Ownership:* `observed` (no record), `declared` (a person signed a snapshot of it), `managed` (Lattice applied it), `retired` (declared as gone; still running is an imbalance).

*Health:* `running`, `stopped`, `failed`, `flapping`, `unknown`. An expired fact is `unknown`. A stopped service whose unit is disabled is `stopped` and never an incident.

Adopting takes a snapshot of `service.spec` and `service.listen`, a person signs it, and the node is not touched. The snapshot is stored in the state under the node id and the local key, so renaming a node id carries it along. From then on a *mismatch* is drift. `QueryDrift` also returns expired and missing facts (`graph/store.go:1008`, `:1023`); those are `unknown`, or an offline node would report every declared fact as drift. The existing `WorkloadUnit` records are migrated into snapshots and that type is retired, so there is one store of intent.

## 5. Node side

Two collectors, `units` and `containers`, replace `services` and `docker`. They stay separate because the server replaces a source's rows as a whole: if one collector did both, a Docker timeout would erase units or keep stale containers fresh. A step that fails sends nothing, and its facts expire.

1. **Processes, every 60 s.** `/proc/<pid>/cgroup`, `comm` and the `exe` link. Python did this in 2 ms at the median and 11 ms at worst across the fleet.
2. **Sockets, same pass.** One shared `ss -tunlpmH`, joined through the PID's cgroup. 9 ms median, 111 ms worst.
3. **systemd, when the set of cgroups changes, otherwise every 5 minutes.** Names from `list-units --all` and `list-unit-files`, then one `systemctl show` with a fixed property list and explicit names (systemd 247 returns nothing for `show --type=service`). 121 to 329 ms on five nodes. This finds a crash loop that has no process at the moment of the scan.
4. **Docker, only when `docker.service` is already running.** `GET /containers/json`, never inspect. Dialling the socket where Docker is socket-activated would start it. Published ports come from the API, so `docker-proxy` stops appearing as a service. Host-network containers get their ports from `ss`.
5. **Usage, every 5 minutes (S5).** `memory.stat`, `cpu.stat` and `io.stat` of each service's cgroup. Memory is `anon` plus swap. `memory.current` counts page cache: it read 172 MB for an agent that uses 27.

**What leaves the node** is an explicit schema: field names, types, lengths and the permitted label keys. Never read: `environ`, `cmdline`, container inspect, the unit properties `ExecStart`, `Environment`, `StatusText` and `Description`, or journal text. The full executable path stays on the node and only its last part is sent. A test plants secret markers in all of these places and searches the batches, the offline file and the logs for them.

**Peers of outbound services** need care. For a proxy or an egress node, the remote addresses are the sites its users visit, and they must not reach the control plane. The default is a connection count. Remote addresses are sent only for units an operator names, such as `frpc`.

The agent skips all collection while the control plane is unreachable (`main.go:768`), so scanning moves to its own loop and keeps state changes in a small capped file. A full scan must add no more than 5 MB to the agent's peak memory on the 174 MB node, or the rollout stops.

### Our own services, and everyone else's

Both get a full row with no work on their side. A service may add more in one of three ways, in rising order of effort: a small JSON file in `/etc/lattice/services.d/`, two Docker labels, or answering `GET /__lattice/v1/inspect` on a local socket (LWP v1, which has a Go SDK). The operator's own projects should do the third, since they have facts no outside observer can see, such as queue depth and connected workers.

Third-party daemons get a catalogue entry instead:

```yaml
- kind: dnsproxy
  match: { unit: "dnsproxy*.service", exe: dnsproxy }
  name: DNS proxy
  category: network/dns
  expect: { public: [53, 853, 443] }   # anything else public is worth a look
```

## 6. Incidents

The evaluator keys an incident by kind and node and drops a second one on the same key (`incidents.go:143`, `:178`), so two failing units on one node would be one incident. S2 first adds a subject to the record and the key.

| Kind | Condition | Slice |
|---|---|---|
| `service.failed` | unit failed, and enabled or declared | S2 |
| `service.crash_loop` | restarts rising across two scans, executable missing, or a container `restarting` on two scans | S2 |
| `control.lost` | a protection Lattice applied and confirmed is absent from a fresh report | S2 |
| `cert.renewal_failing` | a renewal is due and did not happen; critical only when a service was seen using the certificate | S2 |
| `ledger.drift` | declared and observed differ on two scans | S3 |
| `exposure.unexpected` | a service listens publicly on a port its catalogue entry and its security group do not expect | S3 |

Loose processes (listening publicly, or over 100 MB for a day), expired certificates without a seen use and exited containers are ledger rows with a clean-up action. They never send a message.

**A protection is checked on every report, not only after a boot.** In the case that prompted this rule, the gate loaded correctly at boot. Days later someone restarted the distribution's `nftables` service, whose configuration starts with `flush ruleset`, and that removed every table on the machine including Lattice's. The unit that installed the gate still read `active (exited)`. The evidence for this kind already exists on the server: the confirmed stage and the table list in the firewall report (`server_sshguard_status.go:161`, `:329`). The plan that installs such a table must also stop the next flush from removing it.

**Every incident says who depends on the thing before it is ranked.** The survey found a certificate close to expiry whose renewal had failed for weeks. It looked like the most urgent item in the fleet. The configurations that used it had been moved aside two months earlier, and no running service names it. The right action was deletion. So what depends on a thing is `named`, `none` or `unknown`.

**A use can be seen, its absence cannot (changed while building S2).** The first plan had the agent prove that no local service uses a certificate. Two reviews kept finding uses it could not see, and on real nodes the proof never succeeded. The agent now reports only the uses that a TLS handshake showed. A certificate without a seen use gets at most one warning, never a critical message, and appears as a possible leftover a week after it expired. No text says that it is unused or can be deleted.

Observe-only nodes raise incidents like any other node, and never offer a fix button.

## 7. Changes

### Deploying a native service

systemd reads `/run/systemd/system` before `/usr/local/lib/systemd/system`, and `/run` is empty after a boot. A trial uses that:

1. **Preflight.** Refuse if the unit has a file in `/etc` or an unknown drop-in, if disk or `/run` space is short, or if another trial holds the lock. Fetch the artifact and check its sha256 on the node.
2. **Trial.** Stop the old version. Write the trial unit to `/run` through a temporary file and a rename, with `Restart=no`, a health check as `ExecStartPost`, and both `OnFailure=` and `OnSuccess=` pointing at a revert unit. Arm a deadline timer. Reload, confirm that systemd resolved the unit to the `/run` file, start.
3. **Revert.** It runs when the service exits for any reason, fails its check, or the deadline passes without a commit. It takes the same lock and acts only on its own trial id.
4. **Commit.** After the watch period, check that the running executable is the artifact, keep the previous unit, write the new one to `/usr/local/lib`, remove the `/run` copy, cancel the timer, reload. The process is not restarted.

Tested on 2026-12-22 in containers with systemd 252 and 257, which 40 of the 43 nodes run. The old version came back by itself after each of these: exit 1, exit 0, exit 0 and exit 3 after five seconds, failed check, missing binary, nobody committing, and a reboot during the trial. It was running again within about 0.3 s of the failure being detected. An `/etc` override was refused, a late revert of an older trial left the newer one alone, and a commit kept the PID.

The first version of this test passed while the new version never ran. `daemon-reload` applied `OnSuccess=` to the old process, and stopping it triggered the revert. That is why step 2 stops the old version first, and why the acceptance check asserts that the new version actually started.

Not covered: a process that hangs after passing its check (the agent checks again before it commits), a full disk, SELinux enforcing, dependents and socket units, and systemd 247. Rollback does not restore data, so a release that migrates data says so and gets no automatic revert. systemd refuses to reload with less than 16 MB free in `/run`, and the 174 MB node has exactly 16.

### Who may order a change

Today an approval is a record on the control plane, so whoever controls that machine can run root scripts on every node that allows execution. Signing deployments does not fix this alone, because tasks, the terminal, agent updates and the IP script are separate root paths. S6 therefore does two things on each node it is enabled for:

- The final plan, with every default filled in, is signed by a key the operator holds. The agent checks signature, target, expiry and a one-time id that it remembers across reboots. The digest covers everything that is executed; today it leaves out the canary count, wave size, timeout and post-conditions, and is computed before the canary default is applied (`server_sovereign_v3.go:876`, `:995`).
- Tasks, terminal and agent updates on that node need the same signature or are switched off.

Only a node where both hold may be described as safe from a stolen control plane. Nodes that hold other people's data run the agent with `-no-exec`. A label is not isolation.

### Publishing a hostname

One plan contains the DNS record, the certificate, the ingress rule and the access rule. Ingress stays closed until the real access policy has passed two tests against the intended hostname and origin: an anonymous request is refused and an authorized one is served. Only then is the DNS record created. On failure ingress closes first, because removing a DNS record does not stop clients that have the address cached.

Lattice records the provider's id for each record it creates and changes only those, and only while their content is still what it wrote. It also leaves a comment on the record for people (100 characters on Cloudflare's free plan; tags need Pro). All other records are imported read-only. The write token is limited to one zone. `passkey_session` stays unavailable until the tests above pass for it.

## 8. Idle capacity

The survey counted 247 GB of memory with 160 GB available, most of it on a few machines, and one 16-core, 32 GB machine that runs nothing but the agent.

S5 answers "where could this run" with one list: sustained free CPU and memory, disk, monthly traffic left, architecture, region, reachability, price and renewal date, with the reason a node is excluded. It is a sort order on the Nodes page and a call an agent can make.

S6 uses the capacity: a worker is a normal deployment with `MemoryMax`, `CPUQuota`, a low CPU weight and an I/O limit. The first real one should be a worker for the operator's existing task runtime on the idle machine. If nothing useful has run there after 30 days, the honest answer is a smaller machine, and the ledger shows its bill in the same row.

## 9. Product

Lane: Product. The person is one operator, usually checking in for a minute, sometimes from a phone, sometimes through an agent. The outcome is knowing what is wrong and what it affects without opening a terminal. The existing visual system is kept.

### Navigation

S4 merges two pages, Cloud Services and Asset graph, into **Services**, and redirects the old paths. The other sections stay and are linked from each service. A larger merge was considered and refused: the inbound firewall is a sandboxed plugin page, the SSH guard has its own scope and a two-step revert, and Upcoming tracks four kinds of expiry, not bills. The object pages do the joining, so the menu does not have to.

### The first screen

Home keeps its order, with the attention list leading, and keeps approvals, renewals, spend and maintenance. The Cloud Services card is replaced by the balance of the ledger. On a phone each attention row takes two lines and the ledger is a grid of two by three.

```
Attention                                             43 of 44 nodes, oldest scan 40 s
! edge-3    SSH gate no longer in effect              affects: ssh        [Review plan]
! batch-1   worker.service restarted 140,084 times    affects: unknown    [Open]

Ledger      211 services   3 failed   2 drifted   4 unexplained   11 unused   1 unknown
```

### One service

The signature element is the neighbourhood of a service on one line: what reaches it on the left, the service in the middle, what it reaches on the right, each with its state and the age of the evidence. Several hostnames or backends collapse into a count that opens. An unknown hop is drawn as unknown and never skipped. Under 640 px the three parts stack. The page makes one request, `GET /api/services/{id}`.

```
bark-server                                                running 41 d, 0 restarts
node edge-2        systemd/bark-server.service    declared by you on 22 Dec

 REACHED BY                              SERVICE                 REACHES
 bark.example.org  proxied, 12 s ago     127.0.0.1:7001          1 connection
   certificate     62 days left          listening, 40 s ago     addresses not collected
   :443            allowed by sg-edge
   nginx           ok

Declared      listens on 127.0.0.1:7001                    matches
Machine       $5 a month, renews 10 Jan, 2 GB, 1.1 GB available
Also here     nginx, frps, nezha-dashboard, lattice-agent, lattice-witness
```

Cost stays on the machine. Splitting a $5 server across seven services would invent a number.

### Finding things

The command palette searches services, ports, hostnames, IP addresses, images, certificates and providers: `:7001`, `bark` and `git.example.org` each lead to one object. The same filters are in the URL and in the CLI.

### Map

Three defects, all confirmed in code. At zoom 1 the map cannot be moved sideways (`fleetMapModel.ts:360`). Zooming after wrapping jumps back, because `zoomAround` and `animateTo` clamp to a single world. Marks on the neighbouring copies ignore the pointer (`FleetMap.vue:1203`). The fix is one wrapping rule used by pan, zoom and glide, copies that respond, and a deeper zoom limit with a finer coastline loaded on demand. It depends on nothing else here.

## 10. What goes away

- Process-name identity, the hardcoded `"running"`, the server's skip list, the 500-row limits on discovery (`server_sovereign_v31.go:457`, `:639`), and the made-up port 53 listeners for a DNS server whose ports are unknown (`:706`).
- `last_applied_at` on adoption, and `WorkloadUnit` once its records are snapshots.
- The Quadlet compiler and the managed database, custom driver and SDK tabs, until something uses them.
- Fact keys nothing writes, such as `edge.radio` and `sensor.reading`. A key ships with the view or rule that reads it, and projecting an unregistered key becomes an error.
- A second monitoring agent, where one runs beside Lattice's, once S5 covers what it is used for.

## 11. Slices

Each slice ships on its own and is useful if the next one never happens. S1 to S5 change nothing on a node except the agent binary.

| Slice | Delivers | Done when a script shows | Stop if |
|---|---|---|---|
| **S1 Roster** | `units` and `containers` collectors, new ids, coverage and age per source, `GET /api/services` with per-node scopes, observed services on the node page, first catalogue, the old discover tab moved onto the new ids | against a fresh survey: every running or failed local unit, user unit and container is present; no id covers two units; each node lists its own agent; loose processes are counted; killing Docker mid-scan turns containers `unknown` and leaves units alone | a planted secret marker leaves a node, or peak memory grows over 5 MB on the smallest node |
| **S2 Attention** | incident subjects, the S2 kinds, certificate lineages, consumers, retired services resolved | known faults each appear once and separately per unit; a second run sends nothing; an expired certificate that nothing renews or was seen using sends nothing; flushing the firewall on a test node reports `control.lost` | a false healthy, or a repeat without a change |
| **S3 Balance** | snapshots, migration of `WorkloadUnit`, mismatch-only drift, `exposure.unexpected`, fail-closed projection | a wrong declared port shows as drift and clears when signed again; an offline node adds no drift; rebuilding the graph gives the same answers | it needs a second store of intent |
| **S4 One object** | read-only Cloudflare import, cross-node edges, Services list and page, ledger card, palette search | one call returns listener, hostname, certificate, rule, machine and cost; an unparsed hop shows as unknown; layout audit clean at 1440, 768 and 375 | the page needs a second request |
| **S5 Usage** | samples in the metrics store, placement list, offline buffer with capture times | reported memory is within 10% of `anon` plus swap; a fault during a control-plane outage arrives with its own time; every excluded node has a reason | control-plane memory grows by more than 10% |
| **S6 Trial deploys** | signed final plans, the trial, one personal node, then one worker on the idle machine | the cases of section 7 on a real node with the agent stopped, each asserting that the new version ran; replayed, expired, altered and mis-targeted plans refused | fewer than three real deployments in two months, or it needs generic root scripts |
| **S7 Publish** | one hostname on one test zone | anonymous refused and authorized served after every injected failure and after a restart; no foreign record changed | any exposure not in the plan |
| **S8 Agent interface** | `lattice` CLI and an MCP server over the same API: read, explain, and after S6 propose | a token limited to one node gets nothing about another in any object, relation, total or cost; every write except a proposal is refused; text found on nodes is passed as data | an agent reads outside its scope |
| **M Map** | section 9, Map | a wrapped position survives zoom, a mark on a copy opens its node | none |

Order: S1, S2, S3, S4, then S5 and the read half of S8, then S6, then S7. M can go at any time.

**S1 result.** Compared with `systemctl`, the user cgroups and `docker ps` on 43 nodes, all 883 units, user units and containers are in the list, no id covers two of them, and every node lists its own agent. Peak memory of the agent on the 174 MB node is 19 MB. Three things differ from the plan. A batch holds at most 500 services, running and failed ones first, and its source then reads `partial`. Restart counts carry two digits, so that a crash loop does not rewrite the node's rows on every scan. A user unit that failed is not listed, because only user units with a process are seen. A stopped Docker turning its containers `unknown` is covered by tests and was not tried on a live node.

**S1 cutover.** The graph has no reaper: a source's rows leave only when that source sends a full batch. The server registers the new keys first and then retires the `services` and `docker` sources of a node when its first `units` batch arrives. An agent upgraded before the server would have its batches rejected whole. A node id that breaks the id grammar has to be renamed first, because all of its facts are refused today.

## 12. Not verified

- Trial deploys on a real node, on systemd 247 and with SELinux enforcing.
- Whether enabling I/O accounting for a slice is worth its cost.
- The read-only Cloudflare token exists and was checked against zones, records, certificates, rules, tunnels and subscriptions. The import itself is not written.
- One Mac in the fleet refuses tasks and was not surveyed. launchd is out of scope for S1.
- The page sketches have not been rendered. S4 goes through the design gates before any code.

## 13. What the review changed

All four reviewers refused the first draft. The changes that mattered:

- Incidents need a subject, or two failing units on a node become one.
- Drift counts mismatches only, or an offline node drifts everything.
- `control.lost` moved to S2 and uses evidence that already exists.
- One collector became two, so a Docker failure cannot make old state look fresh.
- The trial had no answer for a clean exit, a dead agent or an `/etc` override. It was redesigned and tested again.
- "A stolen control plane cannot make changes" was false while other root paths exist. The claim is now conditional.
- The menu merge went from fourteen pages to two.
- The guest slice was cut, and agent reads now wait for per-node scopes.
- Remote addresses of proxies are not collected, because they are what users visit.
