#!/bin/zsh
# serve_gate.sh DIR PORT: the server a UI gate audits (check.mjs, cls.mjs). A clean export of HEAD in DIR/x with DIR/out
# laid over it (the change being gated, at the same paths as in the repo), served read-only on 127.0.0.1:PORT. Writes
# DIR/base.txt (the HEAD it exported) and DIR/srv.pid; DIR/del.txt, if present, lists tracked files the change deletes.
# The database and secrets come from an env file: $PROVENANCE_ENV_FILE, by default ~/.config/provenance/local.env.
#
# GATE-ONLY SETTINGS (PM, 11 Dec 2026): never the app's defaults, never production. The audit opens ~760 views in ~15
# minutes from one address, and every page fetches /v1/stats (the shell) besides its own API calls, so per address:
# public 3000/min and stats 3000/min (the stats default is 30/min: the audit's 30 s 429 retries came from it), demo
# 1000/min and 50000/day. Chat off and no on-demand ingestion, as in production at launch; the 40 showcase companies.
R=${0:A:h:h:h}; D=$1; PORT=$2; X=$D/x
[ -n "$D" ] && [ -n "$PORT" ] || { echo "usage: serve_gate.sh DIR PORT"; exit 2; }
[ -f $D/srv.pid ] && kill $(cat $D/srv.pid) 2>/dev/null
rm -rf "${X:?}" $D/audit.ok && mkdir -p $X $D/out && (cd $R && git rev-parse --short HEAD > $D/base.txt && git archive HEAD) | tar -x -C $X && cp -R $D/out/ $X/ || exit 9
[ -f $D/del.txt ] && for f in $(cat $D/del.txt); do rm -f $X/$f; done
( set -a; source "${PROVENANCE_ENV_FILE:-$HOME/.config/provenance/local.env}"; set +a
  export PUBLIC_SHOWCASE_CIKS=320193,789019,1652044,1065280,1067983,1018724,2115436,34088,1000184,1094517,1046179,19617,1898496,107140,1091748,93410,18230,935036,1385157,47217,1404655,1561550,1571996,29905,1492869,96271,1004155,93751,1707925,1114448,1306965,353278,1329099,1736541,1737806,1552000,1383650,1094831,718940,1610520
  export CHAT_ENABLED=false ON_DEMAND_INGESTION_ENABLED=false STATS_REFRESH_SECONDS=0
  # F-042 (PM, 23 Dec): the dated screen refuses what production refuses, read from the export's compose.prod.yml (one
  # list: no copy of it here); a compose without the key leaves it empty, as before
  DATED_SCREEN_BLOCKED=$($R/.venv/bin/python -I -c 'import sys, yaml; e = yaml.safe_load(open(sys.argv[1]))["services"]["app"]["environment"]; print(e.get("DATED_SCREEN_BLOCKED", "") if isinstance(e, dict) else "")' $X/deploy/compose.prod.yml) || exit 9; export DATED_SCREEN_BLOCKED
  export PUBLIC_RATE_LIMIT_PER_MINUTE=3000 STATS_RATE_LIMIT_PER_MINUTE=3000 DEMO_RATE_LIMIT_PER_MINUTE=1000 DEMO_REQUESTS_PER_DAY=50000
  cd $X && exec $R/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port $PORT ) > $D/srv.log 2>&1 &
echo $! > $D/srv.pid; sleep 8; curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:$PORT/healthz
