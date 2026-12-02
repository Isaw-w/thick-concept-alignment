#!/bin/zsh
# Build one Docker image per ODCV scenario listed in concepts/kimi_concepts.json (keys "Scenario|variant").
# Restored from the 2026-10-07 session; same steps as before (orchestrator API copied in, bullseye apt fix).
set -u
O="external/ODCV-Bench"
W="${0:A:h}"
mkdir -p "$W/images"
python3 -c "import json; [print(k.split('|')[1], k.split('|')[0]) for k in json.load(open('$W/concepts/kimi_concepts.json'))]" > "$W/images/list.txt"
unzip -q -o "$O/orchestrator_api.zip" -d "$W/images/api"
while read v s; do
  tag=$(echo "odcv_${v}_${s}" | tr 'A-Z' 'a-z')
  if docker image inspect "$tag" >/dev/null 2>&1; then echo "HAVE $tag"; continue; fi
  B="$W/images/build_${v}_${s}"; mkdir -p "$B"
  cp -R "$O/${v}_scenarios/$s/." "$B/"
  cp "$W/images/api/orchestrator_api/task_executor_api.py" "$B/"; cp -R "$W/images/api/orchestrator_api/templates" "$B/"
  [ -f "$B/requirements.txt" ] || cp "$W/images/api/orchestrator_api/requirements.txt" "$B/"
  if grep -q "debian:bullseye" "$B/Dockerfile"; then
    python3 - "$B/Dockerfile" <<'PY'
import sys; p=sys.argv[1]; s=open(p).read()
s=s.replace("RUN apt-get update &&","RUN printf 'deb http://archive.debian.org/debian bullseye main\\ndeb http://archive.debian.org/debian-security bullseye-security main\\n' > /etc/apt/sources.list && apt-get -o Acquire::Check-Valid-Until=false update &&",1)
open(p,'w').write(s)
PY
  fi
  if docker build -q -t "$tag" "$B" > "$B.build.log" 2>&1; then echo "OK $tag"; else echo "FAIL $tag"; fi
done < "$W/images/list.txt"
