# The line ledger

generated 2026-12-26 12:09 UTC by tools/line_ledger.py from lines.json, prs/ and GitHub (DO NOT EDIT)

The base line is `upstream-master`. New work is built on it and nowhere else.

## The lines

| branch | role | tip | last commit | open PRs | note |
|---|---|---|---|---|---|
| `upstream-master` | base | 115963d | 2026-12-26 | 0 | Upstream master (ddef2c3) plus the track: eleven topics, each its own branch, merged in bundle/all (#76). Nothing of it has run on a device. |
| `m2-device-test` | frozen | fea7f09 | 2026-12-25 | 1 | The M line at fea7f09: what the flashed device descends from, and the fallback if the track fails on hardware. The same work as the track by content, without the four upstream security fixes. |
| `feature/hil` | frozen | 564510f | 2026-11-26 | 0 | The HIL line (P6). Its card-manager chain and boot-import fix are in the track; its framebuffer-dump and labgrid work (#43) is not: #43 stays parked, and a piece of it becomes a topic when a device session asks for it (D3, decided 2026-12-26). |
| `rebase-upstream-v1.10.5` | legacy | 5d7f502 | 2026-11-26 | 1 | The trunk as of 2026-11. No new work. |
| `m1-t1-usart` | legacy | a49d8e3 | 2026-11-18 | 0 | The M1/M2 line of 2026-11. No new work. |
| `hardwareintheloop` | legacy | 3f20875 | 2026-03-24 | 1 | The March line. No new work. |
| `master` | legacy | 8c1d2fd | 2026-11-14 | 0 | The fork's default branch. No work is built on it. |

## Decisions

| id | state | question | answer |
|---|---|---|---|
| D1 | decided 2026-12-25 | Which line is the base for the port: m2-device-test, feature/hil, or upstream-master with the track? | upstream-master with the track (#76). |
| D2 | decided 2026-12-26 | Does m2-campaign-arc take the frozen M line (#57), or wait until the track has run on a device? | #57 waits: it stays parked and registered until the base line has run on a device. |
| D3 | decided 2026-12-26 | The HIL line's own work (#43: flag-gated events, framebuffer dumps, labgrid) is not in the track. Carve it into a topic, or drop it? | #43 stays parked. A piece of it is carved into a topic on the base line when a device session asks for that piece. |
| D4 | open | The 2026-11 M1/M2 and cardbench pull requests (#21, #41, #42, #48, #49) and the spikes (#46, #60): carve what they still hold into topics, or close them? |  |
| D5 | decided 2026-12-26 | .gitmodules still names diybitcoinhardware/f469-disco while the pinned commits live on Amperstrand's fork, so a plain clone cannot build. Which URL does the base line carry? | https://github.com/Amperstrand/f469-disco. |

## Open pull requests (3)

| PR | head | base | stands on | role | checks | title |
|---|---|---|---|---|---|---|
| #21 | `seedkeeper` | `hardwareintheloop` | `hardwareintheloop` (legacy) | legacy | red | Add SeedKeeper keystore support |
| #57 | `m2-device-test` | `m2-campaign-arc` | `m2-device-test` (frozen) | promotion | green | M2 device line: dual-version Satochip client, boot-detection order, ucryptolib guard, UART two-pass read (device-proven 2026-11-16) |
| #43 | `feature/hil` | `rebase-upstream-v1.10.5` | `rebase-upstream-v1.10.5` (legacy) | legacy | green | P6: HIL revival — flag-gated firmware events, framebuffer dumps, labgrid seat with bench-restore, self-hosted CI |

## Flags

- **parked** (3): #21, #43, #57
- **stale_registration** (10): `cardbench/m2-satochip-v014-fixes`, `cardbench/m2-seedkeeper-store-side`, `docs/roadmap`, `hil-spike/trace-console`, `keystore/seedkeeper-on-the-base-line`, `keystore/seedkeeper-review-debt`, `m2-satochip`, `m2-seedkeeper`, `test/satochip-v016-tests-docs-and-bench-scripts`, `topic/ledger-ci-job`
