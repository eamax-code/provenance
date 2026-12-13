#!/bin/zsh
# commit_stage.sh LIST MESSAGE: commit exactly the gated files, through the index, without touching anyone
# else's work. LIST has one line per file, PATH (the working copy) or PATH=SRC (another file landed at
# PATH); MESSAGE is a file holding the commit message.
#
# WHAT IT ENFORCES (project policy since 11 Dec 2026, PM):
# - The gate passed on PostgreSQL, on this HEAD, with these exact files: run_pg_gate.sh's stamp
#   (GATE_STATE_DIR/stamp.$GATE_ID) must say db=postgresql and the current HEAD, and list every landed
#   file with the same git blob hash. A SQLite pass, a stale HEAD or an edit after the gate: no commit.
# - Nothing else is committed: the index must be empty to start, and only the listed paths are staged.
# - Other edits in the working copy stay: a working copy holding other sessions' or held work becomes a
#   3-way merge of (HEAD, working copy, landed file); a conflict stops before the commit and changes
#   nothing (11 Dec: copying a landing file over the working copy lost held hunks once).
# - Never cp a generated or landing copy into the shared tree first (13 Dec: that erased a peer's
#   hunks before this script ran, and the merge had nothing left to keep). List PATH=SRC here, or
#   bring files into the working copy with land_generated.sh (docs/operations.md, "Generated files").
# - After the commit, every landed path in HEAD equals its source byte for byte (exit 1 otherwise).
#
# Environment: GATE_ID (required), GATE_STATE_DIR (default ~/.cache/provenance-gate); KEEP_WT="p1 p2"
# names paths whose working copy already is the landing copy. Exit codes: 2 index not empty, 3 merge
# conflict, 4 no matching PostgreSQL stamp, 1 mismatch after the commit.
set -e
R=${0:A:h:h:h}
cd $R
list=${1:?usage: commit_stage.sh LIST MESSAGE}; msg=${2:?usage: commit_stage.sh LIST MESSAGE}
[[ $list == /* ]] || list=$OLDPWD/$list; [[ $msg == /* ]] || msg=$OLDPWD/$msg
git diff --cached --quiet || { echo "ABORT: the index already holds staged changes"; exit 2; }
STAMP=${GATE_STATE_DIR:-$HOME/.cache/provenance-gate}/stamp.${GATE_ID:?set GATE_ID to the passing run_pg_gate.sh run}
[[ -f $STAMP ]] || { echo "ABORT: no passing PostgreSQL gate stamp for GATE_ID=$GATE_ID"; exit 4; }
[[ "$(head -1 $STAMP)" == "db=postgresql head=$(git rev-parse HEAD)" ]] || {
  echo "ABORT: the gate stamp is not a PostgreSQL pass on this HEAD"; exit 4; }
src_of() { local line=$1 p=${1%%=*} s=${1#*=}; [[ $s == $p || $s == $line ]] && s=$R/$p; print -r -- $s; }
for line in $(cat $list); do
  p=${line%%=*}; src=$(src_of $line)
  grep -qx -- "$p=$(git hash-object -- $src)" $STAMP || { echo "ABORT: $p is not the file the gate passed"; exit 4; }
done
tmp=$(mktemp -d)
paths=(); merged=()
for line in $(cat $list); do
  p=${line%%=*}; src=$(src_of $line)
  paths+=$p
  mkdir -p $tmp/${p:h}
  if [[ " ${KEEP_WT:-} " == *" $p "* ]]; then
    cp $p $tmp/$p.wt
    merged+="$p(kept)"
  elif [[ -f $p ]] && git cat-file -e HEAD:$p 2>/dev/null; then
    git show HEAD:$p > $tmp/$p.base
    if cmp -s $p $tmp/$p.base || cmp -s $p $src; then
      cp $src $tmp/$p.wt
    else
      cp $p $tmp/$p.wt
      if ! git merge-file -q $tmp/$p.wt $tmp/$p.base $src; then
        echo "ABORT: $p: the working copy's other edits conflict with the landing copy"
        rm -rf $tmp; exit 3
      fi
      merged+=$p
    fi
  else
    cp $src $tmp/$p.wt
  fi
done
for line in $(cat $list); do
  p=${line%%=*}; src=$(src_of $line)
  mode=100644; [[ -x $src ]] && mode=100755
  git update-index --add --cacheinfo $mode,$(git hash-object -w -- $src),$p
done
git commit -q -F $msg
for p in $paths; do mkdir -p ${p:h}; cp $tmp/$p.wt $p; done
rm -rf $tmp
bad=0
for line in $(cat $list); do
  p=${line%%=*}; src=$(src_of $line)
  git show HEAD:$p | cmp -s - $src || { echo "MISMATCH $p"; bad=1; }
done
echo "$(git log --oneline -1) | files: ${#paths} | mismatches: $bad | working copies merged: ${merged:-none}"
exit $bad
