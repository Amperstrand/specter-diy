# Coordination: where each thing is tracked

One repository, one base line, one place to read before opening a branch.
The progress thread is the roadmap issue, #90.

| What | Where | Written by |
|---|---|---|
| The lines, their roles, the decisions | `docs/coordination/lines.json` | hand |
| Each pull request's role and one line about it | `docs/coordination/prs/<head-branch>.json`, carried by that pull request | hand |
| Where everything stands now | `docs/coordination/LEDGER.md` | `python3 tools/line_ledger.py render` |
| Landings, changes of line, decisions | comments on the roadmap issue, #90 | hand |

`LEDGER.md` is generated: never type in it. What it says about pull requests
comes from GitHub when the tool runs.

## Before you open a branch

1. Read `LEDGER.md`. If the thing you are about to do is already open, add to
   that branch instead of opening another.
2. Branch from the base line, or from the topic you extend. Not from a line
   marked `frozen` or `legacy`.
3. Open the pull request with its registration file. The `line-ledger` job in
   CI (in `.github/workflows/test.yml`) fails without one, and says so;
   `python3 tools/line_ledger.py check --head <branch>` is the same check.
   One kind of pull request needs no file: one that changes nothing outside
   this directory. The ledger itself is registered by what it is, and the
   check asks only which line it stands on. That is also how a stale file goes:
   the next change to the ledger removes it.
4. If the work needs a new line: stop. It takes the owner's word, and the line
   is written into `lines.json` in the same session.
5. When your change moves what `LEDGER.md` says, run `render` and commit it
   with the change. A bundle that lands topics removes their registration
   files; a file whose pull request is gone is reported as stale. When the
   pull request changes the ledger alone, render with `--head <branch>`: the
   file then says the state once that pull request has landed, and does not
   list it.

## A registration file

`docs/coordination/prs/<head-branch>.json`, the head branch spelled as a path:

```json
{"role": "topic", "about": "one line about what the pull request does"}
```

| role | a pull request that |
|---|---|
| `topic` | does one thing on the base line, or extends one topic |
| `bundle` | merges topics, so that they are tested together |
| `fix` | fixes something already open |
| `promotion` | moves a line onto another line |
| `legacy` | was opened before this ledger existed; parked until a decision names it |
| `tooling` | changes how the work is tracked or built, not the firmware |

The line a pull request stands on is found from its base branch, and from the
pull request whose head branch that is, and so on, until a registered line
comes up. Add `"line": "<branch>"` only when that does not say it.

## A line

In `lines.json`, one entry per branch that carries work:

| role | meaning |
|---|---|
| `base` | the one line new work is built on. Exactly one. |
| `frozen` | kept as a reference; no new work. Pull requests on it are parked, and said so. |
| `superseded` | replaced by the line in `superseded_by`. A pull request on it fails the check. |
| `legacy` | an older line. No new work. Pull requests on it are parked, and said so. |

## The job, until it is in `test.yml`

The job below is what `CI` runs. The session that wrote this ledger could not
push it: its token has no `workflow` scope, and GitHub refuses a push that
creates or changes a file under `.github/workflows/`. Until someone who can
adds it, the check is run by hand (`python3 tools/line_ledger.py check --head
<branch>`), and nothing is red without it. It belongs in `.github/workflows/test.yml`,
as a job beside `native-tests` and `tests`:

```yaml
  line-ledger:
    name: The line ledger
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: read
    steps:
      - name: Checkout
        uses: actions/checkout@v4
      - name: The pull request is registered, and stands on a line that is live
        env:
          GH_TOKEN: ${{ github.token }}
        run: python3 tools/line_ledger.py check
```

It judges the pull request it runs on, and nothing else: it fails for a pull
request without a registration file, for one that stands on no registered
line, and for one on a `superseded` line.

## What the check fails on

For the pull request it runs on, and nothing else:

- no registration file;
- a base branch chain that ends in no registered line;
- a line that is `superseded`.

On every run, the registry itself: exactly one `base`, valid roles, a
`superseded` line that names where it went, decisions with a question and a
state.

Other pull requests are reported, not failed: unregistered, on no line, on a
`superseded` line, parked, and registration files whose pull request is gone.
