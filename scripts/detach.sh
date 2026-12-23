#!/bin/zsh
# Run a long job (the review server, a reader pass, a long gate) detached from the shell that
# started it: its own session and process group (os.setsid), nohup, output to a log file and its
# PID in a file, so the end of a terminal or agent session cannot kill it (docs/operations.md).
#
#   scripts/detach.sh NAME LOGDIR [--cwd DIR] [--awake] -- COMMAND [ARGS...]
#
# --awake keeps the machine from sleeping while the job runs (caffeinate -i -s, an assertion that
# ends with the job; pmset is not touched). macOS idle sleep stalled a SEC read for ~15 minutes at a
# time on 23 Dec; use it for every long job (gates, rebuilds, VACUUM FULL, P3-final, reader passes).
# Off by default. DETACH_CAFFEINATE names the binary (default /usr/bin/caffeinate).
#
# Writes LOGDIR/NAME.log and LOGDIR/NAME.pid, refuses to start when NAME.pid names a live
# process, and prints the PID and process group. The environment is passed on as it is: source
# env files before calling it. Stop the job with: kill -- -$(cat LOGDIR/NAME.pid)
set -eu
name=$1; logdir=$2; shift 2
cwd=$PWD
awake=()
while [[ ${1:-} == --cwd || ${1:-} == --awake ]]; do
  if [[ $1 == --cwd ]]; then cwd=$2; shift 2; else awake=(${DETACH_CAFFEINATE:-/usr/bin/caffeinate} -i -s); shift; fi
done
[[ ${1:-} == -- ]] && shift
(( $# )) || { print -u2 "usage: detach.sh NAME LOGDIR [--cwd DIR] [--awake] -- COMMAND [ARGS...]"; exit 2; }
mkdir -p "$logdir"
pidfile=$logdir/$name.pid
if [[ -f $pidfile ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
  print -u2 "$name is already running (pid $(cat "$pidfile"))"; exit 1
fi
cd "$cwd"
nohup /usr/bin/python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' \
  "${awake[@]}" "$@" >> "$logdir/$name.log" 2>&1 < /dev/null &
pid=$!
print "$pid" > "$pidfile"
sleep 1
if ! kill -0 "$pid" 2>/dev/null; then
  print -u2 "$name exited at once; see $logdir/$name.log"; exit 1
fi
print "$name pid $pid pgid $(ps -o pgid= -p "$pid" | tr -d ' ') log $logdir/$name.log"
