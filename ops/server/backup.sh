#!/bin/bash
# 날마다 03:30에 DB를 통째로 떠 두고 14일이 지난 것은 지운다. 떠 둔 파일이 읽히는지도 바로 확인한다.
# 한 번만 돌리려면: docker compose ... run --rm backup once
set -uo pipefail
save() {
    local file="/backups/arbiter-$(date +%Y%m%d-%H%M).dump" ok=true note
    if pg_dump -U postgres -d arbiter -Fc -f "$file.part" && pg_restore -l "$file.part" > /dev/null; then
        mv "$file.part" "$file"
        find /backups -name 'arbiter-*.dump' -mtime +14 -delete
        note="$(basename "$file"), $(du -h "$file" | cut -f1)"
    else
        rm -f "$file.part"; ok=false; note="DB를 뜨지 못했습니다"
    fi
    echo "$(date '+%F %T') $note"
    psql -U arbiter_owner -d arbiter -q -v ok="$ok" -v note="$note" <<'SQL'
INSERT INTO beats (name, ok, note) VALUES ('backup', :ok, :'note')
ON CONFLICT (name) DO UPDATE SET at = now(), ok = excluded.ok, note = excluded.note;
SQL
    [ "$ok" = true ]
}
if [ "${1:-}" = once ]; then save; exit; fi
while true; do
    next=$(date -d '03:30' +%s); now=$(date +%s)
    [ "$next" -gt "$now" ] || next=$(date -d 'tomorrow 03:30' +%s)
    sleep $((next - now))
    save || true
done
