# The line ledger

generated 2026-12-25 14:13 UTC by tools/line_ledger.py from lines.json, prs/ and GitHub (DO NOT EDIT)

The base line is `upstream-master`. New work is built on it and nowhere else.

## The lines

| branch | role | tip | last commit | open PRs | note |
|---|---|---|---|---|---|
| `upstream-master` | base | ddef2c3 | 2026-12-06 | 13 | Upstream master (ddef2c3) plus the track: eleven topics, each its own branch, merged in bundle/all (#76). Nothing of it has run on a device. |
| `m2-device-test` | frozen | fea7f09 | 2026-12-25 | 1 | The M line at fea7f09: what the flashed device descends from, and the fallback if the track fails on hardware. The same work as the track by content, without the four upstream security fixes. |
| `feature/hil` | frozen | 564510f | 2026-11-26 | 6 | The HIL line (P6). Its card-manager chain and boot-import fix are in the track; its framebuffer-dump and labgrid work (#43) is not (D3). |
| `rebase-upstream-v1.10.5` | legacy | 5d7f502 | 2026-11-26 | 3 | The trunk as of 2026-11. No new work. |
| `m1-t1-usart` | legacy | a49d8e3 | 2026-11-18 | 5 | The M1/M2 line of 2026-11. No new work. |
| `hardwareintheloop` | legacy | 3f20875 | 2026-03-24 | 1 | The March line. No new work. |
| `master` | legacy | 8c1d2fd | 2026-11-14 | 2 | The fork's default branch. No work is built on it. |

## Decisions

| id | state | question | answer |
|---|---|---|---|
| D1 | decided 2026-12-25 | Which line is the base for the port: m2-device-test, feature/hil, or upstream-master with the track? | upstream-master with the track (#76). |
| D2 | open | Does m2-campaign-arc take the frozen M line (#57), or wait until the track has run on a device? |  |
| D3 | open | The HIL line's own work (#43: flag-gated events, framebuffer dumps, labgrid) is not in the track. Carve it into a topic, or drop it? |  |
| D4 | open | The 2026-11 M1/M2 and cardbench pull requests (#21, #41, #42, #48, #49) and the spikes (#46, #60): carve what they still hold into topics, or close them? |  |
| D5 | open | .gitmodules still names diybitcoinhardware/f469-disco while the pinned commits live on Amperstrand's fork, so a plain clone cannot build. Which URL does the base line carry? |  |

## Open pull requests (31)

| PR | head | base | stands on | role | checks | title |
|---|---|---|---|---|---|---|
| #61 | `h7-226-gp` | `feature/hil` | `feature/hil` (frozen) | unregistered | green | gp: explicit-command GlobalPlatform card manager (SCP02/SCP03), CPLC-gated, persisted attempt budget |
| #62 | `split/01-boot-import` | `feature/hil` | `feature/hil` (frozen) | unregistered | green | fix: the wallet imports again (RAMKeyStore) and CI imports main from now on |
| #67 | `h7-scp02-reference` | `h7-226-gp` | `feature/hil` (frozen) | unregistered | green | gp: the SCP02 card challenge is 8 bytes and EXTERNAL AUTHENTICATE carries Le — found by replaying a recorded GlobalPlatformPro session |
| #68 | `h7-registry-lifecycle` | `h7-scp02-reference` | `feature/hil` (frozen) | unregistered | green | gp: name the life cycle byte by what the entry is (07 is SELECTABLE for an application) — stacked on #67 |
| #71 | `h7-install-token-length` | `h7-scp02-reference` | `feature/hil` (frozen) | unregistered | green | gp: close each INSTALL data field with the token length (J3R180 refuses INSTALL [for load] with 6A80 without it) |
| #72 | `h7-install-privileges` | `h7-install-token-length` | `feature/hil` (frozen) | unregistered | green | gp: send three bytes of privileges in INSTALL [for install] (J3R180 answers 6A80 to a zero-length field) |
| #21 | `seedkeeper` | `hardwareintheloop` | `hardwareintheloop` (legacy) | legacy | red | Add SeedKeeper keystore support |
| #40 | `m1-specter-applet` | `m1-t1-usart` | `m1-t1-usart` (legacy) | unregistered | green | M1: slim MemoryCard keystore integration (J3R180-verified client stack) |
| #41 | `m2-seedkeeper` | `m1-t1-usart` | `m1-t1-usart` (legacy) | legacy | green | M2: SeedKeeper client — #22 EEPROM-corruption handling (typed CardStateError, no retry storm) + native repro |
| #42 | `m2-satochip` | `m1-t1-usart` | `m1-t1-usart` (legacy) | legacy | green | M2: Satochip client vs applet v0.16-0.1 — conformance, factory_reset, deprecated-INS purge |
| #48 | `cardbench/m2-satochip-v014-fixes` | `m2-satochip` | `m1-t1-usart` (legacy) | legacy, draft | green | Satochip client: v0.14 silicon conformance fixes (M2, backend #2 evidence) |
| #49 | `cardbench/m2-seedkeeper-store-side` | `m2-seedkeeper` | `m1-t1-usart` (legacy) | legacy, draft | green | SeedKeeper client: store-side (setup + import_secret) + transport contract fixes (M2) |
| #57 | `m2-device-test` | `m2-campaign-arc` | `m2-device-test` (frozen) | promotion | green | M2 device line: dual-version Satochip client, boot-detection order, ucryptolib guard, UART two-pass read (device-proven 2026-11-16) |
| #46 | `docs/roadmap` | `master` | `master` (legacy) | legacy | green | docs: JAVACARD-ROADMAP mirror (issue #45) — M0-M3 status table, gates, testing layers, HIL track |
| #60 | `hil-spike/trace-console` | `master` | `master` (legacy) | legacy | green | hil: trace console for the STM32F469 Discovery board and GCC 13 build fixes |
| #39 | `m1-t1-usart` | `rebase-upstream-v1.10.5` | `rebase-upstream-v1.10.5` (legacy) | unregistered | green | M1: T=1 USART reconfiguration primitive (f469-disco pin + 8-variant hardware evidence) |
| #43 | `feature/hil` | `rebase-upstream-v1.10.5` | `rebase-upstream-v1.10.5` (legacy) | legacy | green | P6: HIL revival — flag-gated firmware events, framebuffer dumps, labgrid seat with bench-restore, self-hosted CI |
| #73 | `feature/gp-card-manager` | `rebase-upstream-v1.10.5` | `rebase-upstream-v1.10.5` (legacy) | unregistered | green | gp: GlobalPlatform card manager (SCP02/SCP03) — the port and its four corrections, one branch on the trunk |
| #76 | `bundle/all` | `upstream-master` | `upstream-master` (base) | unregistered, draft | green | bundle/all: the whole track on upstream master - eleven topics, tree-identical to the dogfooded reference |
| #77 | `topic/test-foundation` | `upstream-master` | `upstream-master` (base) | unregistered, draft | green | test-foundation: setjmp NLR on the unix port; the import smoke runs the wallet's boot import chain |
| #78 | `topic/scard-t1` | `topic/test-foundation` | `upstream-master` (base) | unregistered, draft | green | scard-t1: the reader speaks T=1 to real cards (f469-disco -> dee2d96) |
| #79 | `topic/keystore-javacard-base` | `topic/test-foundation` | `upstream-master` (base) | unregistered, draft | green | keystore-javacard-base: what a Satochip- or SeedKeeper-backed keystore shares |
| #80 | `topic/keystore-satochip` | `topic/keystore-javacard-base` | `upstream-master` (base) | unregistered, draft | green | keystore-satochip: the wallet loads its key from a Satochip card |
| #81 | `topic/keystore-seedkeeper` | `topic/keystore-javacard-base` | `upstream-master` (base) | unregistered, draft | green | keystore-seedkeeper: the SeedKeeper applet, and a check that no print writes seed material |
| #82 | `topic/device-console` | `topic/test-foundation` | `upstream-master` (base) | unregistered, draft | green | device-console: a test console on the board's ST-Link VCP, frozen only where hil_enabled says so |
| #83 | `topic/docs` | `upstream-master` | `upstream-master` (base) | unregistered, draft | green | docs: MemoryCard keystore integration note, F469 bench operations guide |
| #84 | `topic/bench-evidence` | `upstream-master` | `upstream-master` (base) | unregistered, draft | green | evidence: tiers review, overnight HIL campaign, SeedKeeper reader-fix matrix |
| #85 | `topic/flash-fallback-no-qspi` | `upstream-master` | `upstream-master` (base) | unregistered, draft | green | main: hosts and settings live on /qspi only if it is mounted |
| #86 | `bundle/core` | `upstream-master` | `upstream-master` (base) | unregistered, draft | green | bundle/core: the first nine topics on upstream master |
| #87 | `topic/gp-card-manager` | `bundle/core` | `upstream-master` (base) | unregistered, draft | green | gp-card-manager: an explicit-command GlobalPlatform card manager, checked against the reference's own bytes |
| #88 | `topic/test-tiers` | `bundle/core` | `upstream-master` (base) | unregistered, draft | green | test-tiers: one tiered e2e battery - dry, sim, vpcd, cardman, device |

## Flags

- **parked** (18): #21, #39, #40, #41, #42, #43, #46, #48, #49, #57, #60, #61, #62, #67, #68, #71, #72, #73
- **stale_registration** (1): `topic/line-ledger`
- **unregistered** (22): #39, #40, #61, #62, #67, #68, #71, #72, #73, #76, #77, #78, #79, #80, #81, #82, #83, #84, #85, #86, #87, #88
