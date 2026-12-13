#!/bin/zsh
# land_generated.sh EXPORT PATH...: bring generated files from EXPORT (a clean export, or a generator's
# --out folder) into the shared working copy without erasing anyone's uncommitted work.
#
# WHAT IT ENFORCES (PM, 13 Dec 2026, after two losses: AV-17's schema block on 11 Dec and a peer's
# site/index.html hunks on 13 Dec, both from a generated or landing copy copied over the working tree):
# - Each PATH becomes a 3-way merge: base = HEAD's copy, ours = the working copy, theirs = EXPORT/PATH.
#   Uncommitted hunks elsewhere in the file survive; the regenerated parts come in.
# - A conflict in any PATH stops everything before any file is written (exit 3).
# - It never commits: commit with scripts/gate/commit_stage.sh, listing PATH=EXPORT/PATH so the commit
#   holds the export's version and the working copy keeps the merge.
# Never cp a generated file into the shared tree: this script is the way (docs/operations.md,
# "Generated files").
setopt err_exit
R=${0:A:h:h:h}
EXPORT=${1:?usage: land_generated.sh EXPORT PATH...}; shift
[[ $EXPORT == /* ]] || EXPORT=$PWD/$EXPORT
(( $# )) || { echo "usage: land_generated.sh EXPORT PATH..."; exit 2; }
cd $R
tmp=$(mktemp -d); trap 'rm -rf $tmp' EXIT
for p in "$@"; do
  [[ -f $EXPORT/$p ]] || { echo "ABORT: $EXPORT/$p is not a file"; exit 2; }
  mkdir -p $tmp/${p:h}
  if git cat-file -e HEAD:$p 2>/dev/null; then git show HEAD:$p > $tmp/$p.base; else : > $tmp/$p.base; fi
  if [[ -f $p ]]; then cp $p $tmp/$p.ours; else cp $tmp/$p.base $tmp/$p.ours; fi
  if ! git merge-file -q -p $tmp/$p.ours $tmp/$p.base $EXPORT/$p > $tmp/$p.merged; then
    echo "ABORT: conflict in $p between its uncommitted edits and the generated copy; nothing written"
    exit 3
  fi
done
for p in "$@"; do
  mkdir -p ${p:h}
  cmp -s $tmp/$p.merged $p 2>/dev/null || { cp $tmp/$p.merged $p; echo "landed $p"; }
done
