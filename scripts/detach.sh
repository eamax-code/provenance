#!/bin/zsh
# Run a long job (the review server, a reader pass, a long gate) detached from the shell that
# started it: its own session and process group (os.setsid), nohup, output to a log file and its
# PID in a file, so the end of a terminal or agent session cannot kill it (docs/operations.md).
#
#   scripts/detach.sh NAME LOGDIR [--cwd DIR] -- COMMAND [ARGS...]
#
# Writes LOGDIR/NAME.log and LOGDIR/NAME.pid, refuses to start when NAME.pid names a live
# process, and prints the PID and process group. The environment is passed on as it is: source
# env files before calling it. Stop the job with: kill -- -$(cat LOGDIR/NAME.pid)
set -eu
name=$1; logdir=$2; shift 2
cwd=$PWD
if [[ ${1:-} == --cwd ]]; then cwd=$2; shift 2; fi
[[ ${1:-} == -- ]] && shift
(( $# )) || { print -u2 "usage: detach.sh NAME LOGDIR [--cwd DIR] -- COMMAND [ARGS...]"; exit 2; }
mkdir -p "$logdir"
pidfile=$logdir/$name.pid
if [[ -f $pidfile ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
  print -u2 "$name is already running (pid $(cat "$pidfile"))"; exit 1
fi
cd "$cwd"
nohup /usr/bin/python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' \
  "$@" >> "$logdir/$name.log" 2>&1 < /dev/null &
pid=$!
print "$pid" > "$pidfile"
sleep 1
if ! kill -0 "$pid" 2>/dev/null; then
  print -u2 "$name exited at once; see $logdir/$name.log"; exit 1
fi
print "$name pid $pid pgid $(ps -o pgid= -p "$pid" | tr -d ' ') log $logdir/$name.log"
