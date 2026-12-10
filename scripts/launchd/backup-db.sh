#!/bin/zsh
# Daily dump of the local Provenance database (launchd com.eamax.provenance.backup-db).
# Self-contained: it does not run scripts from the repository, which macOS privacy protection
# can refuse to a background job inside ~/Documents ("Operation not permitted", 2026-11-21).
# Writes one line "backup ok ..." or "backup FAILED ..." to the log, and posts the failure to
# ALERT_WEBHOOK_URL (from ~/.config/provenance/local.env) when one is set.
# Remove with: launchctl bootout gui/$(id -u)/com.eamax.provenance.backup-db
# Install (the repository copy is scripts/launchd/backup-db.sh):
#   cp scripts/launchd/backup-db.sh ~/.config/provenance/backup-db.sh
#
# Pruning: a launchd job may write to and remove a file in ~/Documents by its path, but may not
# list the folder ("Operation not permitted"), so a glob there never matched and no dump was ever
# removed (the log's "no matches found", Dec 2026). Each dump this job writes is recorded in
# $MANIFEST (outside ~/Documents), and the oldest beyond $KEEP are removed by their recorded
# path. Hand-made dumps (pre-*.dump and any other name) are never in the manifest, never removed.
# A dump rm cannot remove (macOS refused one the job had not written, 11 Dec) stays in the
# manifest, so the next run tries again, and the "backup ok" line ends "prune stuck on N".
export PATH=/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:$PATH
CONTAINER=provenance-local-pg
BACKUP_DIR=${BACKUP_DIR:-/Users/eswaradabala/Documents/Personal/Projects/apps/provenance-backups}
KEEP=${KEEP:-3}
MANIFEST=${MANIFEST:-$HOME/.config/provenance/backup-dumps.txt}
ALERT_WEBHOOK_URL=$(grep -E '^ALERT_WEBHOOK_URL=' "$HOME/.config/provenance/local.env" 2>/dev/null | cut -d= -f2-)

say() { echo "$(date -u +%FT%TZ) $*"; }

# Remove the oldest recorded dumps beyond $KEEP, by path; keep the manifest to what remains.
# Only names like provenance-2026-12-09T2249Z.dump inside $BACKUP_DIR are ever removed.
PRUNE_STUCK=()
prune_dumps() {
  [[ -f "$MANIFEST" ]] || return 0
  local -a all keep
  local f
  all=("${(@f)$(<"$MANIFEST")}")
  all=(${all:#})  # no empty lines
  (( ${#all} > KEEP )) || return 0
  keep=("${(@)all[-KEEP,-1]}")
  for f in "${(@)all[1,-$((KEEP + 1))]}"; do
    if [[ "$f" == "$BACKUP_DIR"/provenance-20[0-9][0-9]-[01][0-9]-[0-3][0-9]T[0-2][0-9][0-5][0-9]Z.dump ]]; then
      if rm -f -- "$f"; then
        say "removed $f"
      else  # kept in the manifest, so the next run tries again (macOS refused one, 11 Dec)
        say "not removed (rm failed): $f"
        PRUNE_STUCK+=("$f")
      fi
    else
      say "not removed (not a dump of this job): $f"
    fi
  done
  print -rl -- "${(@)PRUNE_STUCK}" "${(@)keep}" > "$MANIFEST.tmp" && mv "$MANIFEST.tmp" "$MANIFEST"
}

# For the "backup ok" line: a prune that keeps failing shows up there, not only above it.
prune_summary() {
  (( ${#PRUNE_STUCK} )) || return 0
  local n=${#PRUNE_STUCK} s=""
  (( n > 1 )) && s=s
  print -r -- "; prune stuck on $n dump$s: ${(j:, :)PRUNE_STUCK}"
}

# sourced (the test, tests/unit/test_backup_prune.py): define the functions only
[[ "$ZSH_EVAL_CONTEXT" == *:file* ]] && return 0
fail() {
  say "backup FAILED: $*"
  if [[ -n "$ALERT_WEBHOOK_URL" ]]; then
    curl -fsS -m 20 -H 'Content-Type: application/json' \
      --data "{\"text\":\"Provenance local backup FAILED: $*\"}" "$ALERT_WEBHOOK_URL" >/dev/null \
      || say "alert could not be sent"
  else
    say "no ALERT_WEBHOOK_URL set; failure only logged"
  fi
  exit 1
}

say "---- backup start"
docker exec "$CONTAINER" pg_isready -U provenance >/dev/null 2>&1 \
  || fail "database not reachable (is Docker running?)"
mkdir -p "$BACKUP_DIR" 2>/dev/null || fail "cannot create $BACKUP_DIR"
touch "$BACKUP_DIR/.write-test" 2>/dev/null && rm -f "$BACKUP_DIR/.write-test" \
  || fail "cannot write to $BACKUP_DIR (macOS privacy protection on Documents?)"

stamp=$(date -u +%Y-%m-%dT%H%MZ)
out="$BACKUP_DIR/provenance-$stamp.dump"
tmp="$out.partial"
start=$(date +%s)
docker exec "$CONTAINER" pg_dump -U provenance -d provenance -Fc -Z 6 > "$tmp" \
  || { rm -f "$tmp"; fail "pg_dump exited non-zero"; }
# A dump that pg_restore cannot list is not a backup.
tables=$(docker exec -i "$CONTAINER" pg_restore --list < "$tmp" 2>/dev/null | grep -c "TABLE DATA")
[[ "$tables" -gt 0 ]] || { rm -f "$tmp"; fail "pg_restore cannot read the dump"; }
mv "$tmp" "$out" || fail "cannot move the dump into place"
size=$(du -h "$out" | cut -f1)
print -r -- "$out" >> "$MANIFEST" || say "could not record $out in $MANIFEST"
prune_dumps
say "backup ok $out $size, $tables tables, $(( $(date +%s) - start ))s$(prune_summary)"
