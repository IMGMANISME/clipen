#!/bin/sh
# Puts this folder in the home folder, where what setting up leaves behind is safe from a tidied Downloads, and runs it there:
#   sh start.sh          sets up (setup.mjs)
#   sh start.sh report   the charts (report.mjs)
# Cloudflare's tool needs Node 22.19. An older Node stays as it is: Node 22 is fetched for this alone, by npx.
from=$(cd "$(dirname "$0")" && pwd -P) || exit 1
to="$HOME/clipen-usage"
mkdir -p "$to" && to=$(cd "$to" && pwd -P) || exit 1
if [ "$from" != "$to" ]; then cp -R "$from/." "$to/" || exit 1; fi
cd "$to" || exit 1
if ! command -v node >/dev/null 2>&1 || ! command -v npx >/dev/null 2>&1; then
  echo '這台電腦沒有 Node。到 https://nodejs.org 下載 LTS 版裝好，關掉終端機再打開，再貼一次同一行。'
  exit 1
fi
what=setup.mjs
if [ "$1" = report ]; then what=report.mjs; shift; fi
if node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 22 || (a === 22 && b >= 19) ? 0 : 1)'; then
  exec node "$what" "$@"
fi
export npm_config_update_notifier=false npm_config_fund=false npm_config_audit=false
echo "你的 Node 是 $(node -v)，不用升級。這次會另外抓 Node 22 來用，第一次要一兩分鐘。"
npx --yes node@22.24.0 -e 0 || {
  echo
  echo '沒抓到 Node 22。先看網路有沒有通，再貼一次同一行。還是不行，把上面幾行貼給我。'
  exit 1
}
exec npx --yes node@22.24.0 "$what" "$@"
