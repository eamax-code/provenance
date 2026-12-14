#!/bin/zsh
# run_pg_gate.sh [PATH | PATH=SRC ...]: the commit gate. The full test suite on PostgreSQL, on a clean
# export of HEAD with the files being landed laid over it (PATH from the working copy, or PATH=SRC from
# another file), so other sessions' uncommitted edits never count. A pass writes a stamp that
# commit_stage.sh requires: no change lands without a PostgreSQL pass on this HEAD with these exact files.
#
# WHY POSTGRESQL (PM, 11 Dec 2026): production runs PostgreSQL; on SQLite (the suite's default) every
# PostgreSQL-only branch (LATERAL, DISTINCT ON, arrays, JSONB, pg_trgm, pgvector, ON CONFLICT, the
# response caches keyed on PostgreSQL's write counters) goes untested. A LATERAL query with a broken
# alias passed the SQLite suite that day. About 11 minutes on a laptop (1,602 tests).
#
# The database: $TEST_DATABASE_URL, or the database "provenance_test" next to $DATABASE_URL (read from
# $PROVENANCE_ENV_FILE, by default ~/.config/provenance/local.env). Its name must contain "test": the
# suite drops and recreates every table in it. The URL is never printed.
#
# Environment: GATE_ID names the run (default "default"; stamp and log are GATE_STATE_DIR/stamp.ID and
# log.ID.<time>, GATE_STATE_DIR by default ~/.cache/provenance-gate); PYTEST_ARGS narrows a run (a narrowed run
# never writes a stamp). Exit code: pytest's.
#
# LINT FIRST (PM, 14 Dec 2026): the gated .py files must pass `ruff format --check` and `ruff check`
# (the export's own ruff settings) before the suite runs; otherwise no stamp and exit 1. A landing copy
# with an unformatted line passed the suite that day and then conflicted in commit_stage.
R=${0:A:h:h:h}
ID=${GATE_ID:-default}
STATE=${GATE_STATE_DIR:-$HOME/.cache/provenance-gate}
mkdir -p $STATE || exit 2
DB=${TEST_DATABASE_URL:-}
if [[ -z $DB ]]; then
  DB=$(set -a; . ${PROVENANCE_ENV_FILE:-$HOME/.config/provenance/local.env} 2>/dev/null; print -r -- "${DATABASE_URL:-}")
  [[ -n $DB ]] && DB="${DB%/*}/provenance_test"
fi
[[ $DB == postgresql* ]] || { echo "refusing: no PostgreSQL test database (set TEST_DATABASE_URL)"; exit 2; }
[[ ${DB##*/} == *test* ]] || { echo "refusing: the test database's name must contain 'test'"; exit 2; }

X=$(mktemp -d) || exit 2
trap 'rm -rf $X' EXIT
(cd $R && git archive HEAD) | tar -x -C $X/ || exit 2
HEADSHA=$(git -C $R rev-parse HEAD)
# one log per run (log.ID.<time>, log.ID points at the latest): a rerun never overwrites a red
# run's log (14 Dec: the record of a flaky failure was lost that way)
STAMP=$STATE/stamp.$ID; LOG=$STATE/log.$ID.$(date +%Y%m%dT%H%M%S)
ln -sf ${LOG:t} $STATE/log.$ID
rm -f $STAMP
hashes=()
for a in "$@"; do
  f=${a%%=*}; src=$R/$f; [[ $a == *=* ]] && src=${a#*=}
  [[ -f $src ]] || { echo "refusing: $src is not a file"; exit 2; }
  mkdir -p $X/${f:h} && cp $src $X/$f || exit 2
  hashes+="$f=$(git -C $R hash-object -- $src)"
done
cd $X
py=()
for a in "$@"; do f=${a%%=*}; [[ $f == *.py ]] && py+=$f; done
if (( $#py )); then
  { $R/.venv/bin/ruff format --check -- $py && $R/.venv/bin/ruff check -- $py; } > $LOG 2>&1 || {
    tail -40 $LOG
    echo "ruff: the gated .py files are not clean (ruff format --check, ruff check): no stamp. log=$LOG"
    exit 1
  }
fi
t0=$(date +%s)
env -i HOME=$HOME PATH=/usr/bin:/bin:/opt/homebrew/bin TEST_DATABASE_URL="$DB" \
  $R/.venv/bin/python -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=none \
  --basetemp=$X.pt ${=PYTEST_ARGS:-} > $LOG 2>&1
rc=$?
rm -rf $X.pt
grep -E "^FAILED|^ERROR|passed|failed" $LOG | tail -40
echo "seconds=$(( $(date +%s) - t0 )) log=$LOG"
if (( rc == 0 )) && [[ -z ${PYTEST_ARGS:-} ]]; then
  { print "db=postgresql head=$HEADSHA"; print -l -- $hashes; } > $STAMP
  echo "stamp=$STAMP"
fi
exit $rc
