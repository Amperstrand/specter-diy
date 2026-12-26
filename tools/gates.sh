#!/usr/bin/env bash
# The gate set of this repository, run the same way anywhere: on a developer's
# machine, on a throwaway machine that holds nothing, in a container.
#
# From a bare Debian or Ubuntu system, --install adds what the gates need, so
# a workspace is rebuilt from this file and the repository alone. Nothing is
# kept anywhere but under --out: copy it out if it is wanted later.
#
# Usage: tools/gates.sh [--out DIR] [--install] [--no-clean]
#                       [--only firmware,hil,unix-tests,native,ledger]
#
#   --out DIR   logs and the table (default: /tmp/specter-diy-gates/<utc stamp>)
#   --install   install the packages the gates need, with apt
#   --no-clean  keep the previous build products (default: make clean first)
#   --only      run these gates and no other
#
# Exit status: the number of gates that failed. A gate that was skipped, for a
# reason the table gives, is not a failure.

set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=""
INSTALL=0
CLEAN=1
ONLY=""
STAMP=$(date -u +%Y%m%dT%H%M%SZ)

while [ $# -gt 0 ]; do
    case "$1" in
        --out) OUT=$2; shift 2 ;;
        --install) INSTALL=1; shift ;;
        --no-clean) CLEAN=0; shift ;;
        --only) ONLY=$2; shift 2 ;;
        -h|--help) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "gates: unknown argument: $1" >&2; exit 2 ;;
    esac
done

[ -n "$OUT" ] || OUT=${GATES_OUT:-/tmp/specter-diy-gates}/$STAMP
mkdir -p "$OUT"

GATES="firmware hil unix-tests native ledger"
is_selected() {
    [ -z "$ONLY" ] && return 0
    case ",$ONLY," in *",$1,"*) return 0 ;; esac
    return 1
}

PACKAGES="build-essential ca-certificates gcc-arm-none-eabi git libffi-dev libgmp-dev libreadline-dev libsdl2-dev make pkg-config python3 python3-venv"

# Root, for the install only.
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
    if command -v sudo >/dev/null 2>&1; then SUDO="sudo"; fi
fi

if [ "$INSTALL" = 1 ]; then
    if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO" ]; then
        echo "gates: --install needs root, or sudo" >&2
        exit 2
    fi
    export DEBIAN_FRONTEND=noninteractive
    {
        $SUDO apt-get update
        $SUDO apt-get install -y $PACKAGES
    } > "$OUT/install.log" 2>&1
    if [ $? -ne 0 ]; then
        echo "gates: the install failed; see $OUT/install.log" >&2
        exit 2
    fi
fi

for tool in git make gcc arm-none-eabi-gcc python3; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "gates: $tool is missing; run with --install on Debian or Ubuntu" >&2
        exit 2
    fi
done

cd "$ROOT" || exit 2

# The Python the tests need, as the CI workflow installs it, in a venv outside
# the tree: without it the native suite skips the tests whose modules are
# missing, and a skipped test proves nothing.
VENV=${GATES_VENV:-/tmp/specter-diy-gates/venv}
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV" > "$OUT/venv.log" 2>&1
    if [ $? -ne 0 ]; then
        echo "gates: no venv at $VENV; see $OUT/venv.log (on Debian and Ubuntu: python3-venv)" >&2
        exit 2
    fi
fi
"$VENV/bin/python" -m pip install -q -r requirements.txt -r test/integration/requirements.txt > "$OUT/pip.log" 2>&1
if [ $? -ne 0 ]; then
    echo "gates: the Python requirements did not install; see $OUT/pip.log" >&2
    exit 2
fi

git submodule update --init --recursive > "$OUT/submodules.log" 2>&1
if [ $? -ne 0 ]; then
    echo "gates: the submodules did not initialise; see $OUT/submodules.log" >&2
    exit 2
fi

{
    echo "commit: $(git rev-parse HEAD)"
    echo "branch: $(git rev-parse --abbrev-ref HEAD)"
    echo "tree: $(git status --porcelain | wc -l) changed paths before the gates"
    echo "os: $(. /etc/os-release 2>/dev/null && echo "${PRETTY_NAME:-?}")"
    echo "kernel: $(uname -srm)"
    echo "cpus: $(nproc)"
    echo "gcc: $(gcc --version | head -1)"
    echo "arm-none-eabi-gcc: $(arm-none-eabi-gcc --version | head -1)"
    echo "python3: $(python3 --version 2>&1)"
    echo "python for the tests: $("$VENV/bin/python" --version 2>&1), a venv at $VENV"
    echo "make: $(make --version | head -1)"
    echo "dirty build tree kept: $([ "$CLEAN" = 1 ] && echo no || echo yes)"
} > "$OUT/env.txt" 2>&1

if [ "$CLEAN" = 1 ]; then
    make clean > "$OUT/clean.log" 2>&1
fi

# gate NAME COMMAND...
# Runs the command with its output in <name>.log. The status of the gate is
# 0 (passed), 1 (failed) or skipped (with the reason in the table).
gate() {
    name=$1
    shift
    if ! is_selected "$name"; then STATUS[$name]="not asked for"; return; fi
    echo "--- $name"
    start=$(date +%s)
    "$@" > "$OUT/$name.log" 2>&1
    rc=$?
    TIME[$name]=$(( $(date +%s) - start ))
    if [ $rc -eq 0 ]; then STATUS[$name]=passed; else STATUS[$name]="failed (exit $rc)"; FAILED=$((FAILED + 1)); fi
}

declare -A STATUS TIME NOTE
FAILED=0

image_note() {
    # size and sha256 of an image the build produced, or why there is none
    is_selected "$2" || return 0
    f=$(readlink -f "$1" 2>/dev/null)
    if [ -n "$f" ] && [ -f "$f" ]; then
        NOTE[$2]="$(stat -c %s "$f") bytes, sha256 $(sha256sum "$f" | cut -c1-16)…"
    else
        NOTE[$2]="no image at $1"
    fi
}

tests_note() {
    # "Ran N" lines, the verdict lines and the skipped count of a unittest log
    [ -f "$1" ] || return 0
    ran=$(grep -o -E '^Ran [0-9]+ tests?' "$1" | awk '{s+=$2} END {print s+0}')
    ok=$(grep -c -E '^(OK|\s*OK)' "$1")
    skip=$(grep -o -E '^OK \(skipped=[0-9]+\)' "$1" | grep -o -E '[0-9]+' | awk '{s+=$1} END {print s+0}')
    if [ -n "$ran" ]; then
        NOTE[$2]="$ran tests, $ok OK lines, $skip skipped"
    fi
}

gate firmware make disco
image_note bin/specter-diy.bin firmware

gate hil make hil
image_note bin/specter-diy-hil.bin hil

gate unix-tests make test
tests_note "$OUT/unix-tests.log" unix-tests

gate native env PATH="$VENV/bin:$PATH" bash -c 'cd test && python3 run_native_tests.py && python3 -m compileall -q ../src ../tools .'
tests_note "$OUT/native.log" native

# A test skipped for a missing module passes silently. More skips than the
# suite is known for is a failed gate; GATES_MAX_SKIPPED changes the number.
skipped=$(grep -o -E '^OK \(skipped=[0-9]+\)' "$OUT/native.log" | grep -o -E '[0-9]+' | awk '{s+=$1} END {print s+0}')
if [ "${STATUS[native]}" = passed ] && [ "${skipped:-0}" -gt "${GATES_MAX_SKIPPED:-1}" ]; then
    STATUS[native]="failed ($skipped skipped, at most ${GATES_MAX_SKIPPED:-1} known)"
    FAILED=$((FAILED + 1))
fi

if ! is_selected ledger; then
    STATUS[ledger]="not asked for"
elif [ -n "${GH_TOKEN:-}${GITHUB_TOKEN:-}" ]; then
    gate ledger python3 tools/line_ledger.py check
else
    STATUS[ledger]="skipped"
    NOTE[ledger]="no GH_TOKEN: the check asks GitHub"
fi

TABLE="$OUT/summary.md"
{
    echo "# specter-diy gates, $STAMP"
    echo
    echo "Commit \`$(git rev-parse --short HEAD)\`, $(git log -1 --format=%s | cut -c1-70)."
    echo "Environment in \`env.txt\`; each gate's output in \`<gate>.log\`."
    echo
    echo "| gate | result | seconds | what it produced |"
    echo "|---|---|---|---|"
    for g in $GATES; do
        echo "| $g | ${STATUS[$g]:-} | ${TIME[$g]:-} | ${NOTE[$g]:-} |"
    done
    echo
    echo "Tree after the gates: $(git status --porcelain | wc -l) changed paths."
} > "$TABLE"

cat "$TABLE"
echo "gates: $FAILED failed; everything is under $OUT"
[ "$FAILED" -lt 125 ] && exit "$FAILED"
exit 125
