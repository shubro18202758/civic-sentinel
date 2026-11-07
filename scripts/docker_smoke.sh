#!/usr/bin/env bash
# Builds the image and checks it end to end against a temporary database and the running model services: sign-in, an upload analysed by the real models,
# a report rendered to PDF with Gujarati text, a backup taken with the bundled PostgreSQL client. Removes the temporary database and the container when done.
# Needs: docker, the argus-sandbox-db container (or adjust below), model services on the usual ports, pdftotext.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT=8903
DB=civic_smoke
PG="docker exec -i argus-sandbox-db psql -U polyoculus -d polyoculus -qAt"
NAME=civic-smoke
cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  $PG -c "DROP DATABASE IF EXISTS $DB" >/dev/null
}
trap cleanup EXIT
docker build -q -t civic-sentinel:1.0.0 . >/dev/null
$PG -c "DROP DATABASE IF EXISTS $DB" >/dev/null
$PG -c "CREATE DATABASE $DB OWNER civic" >/dev/null
docker exec -i argus-sandbox-db psql -U polyoculus -d "$DB" -qAt -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;" >/dev/null
docker run -d --name "$NAME" --network host \
  -e CIVIC_DSN="postgresql://civic:civic_rmc_2026@127.0.0.1:55433/$DB" -e CIVIC_API_HOST=127.0.0.1 -e CIVIC_API_PORT=$PORT -e CIVIC_SCHEDULER=0 civic-sentinel:1.0.0 >/dev/null
for _ in $(seq 1 60); do curl -sf -m 2 "http://127.0.0.1:$PORT/api/meta" >/dev/null && break; sleep 1; done
curl -sf -m 2 "http://127.0.0.1:$PORT/api/meta" >/dev/null || { docker logs "$NAME" | tail -20; echo "FAILED: the API did not start"; exit 1; }
echo "ok   API started in the container"
TOKEN=$(curl -sf -X POST "http://127.0.0.1:$PORT/api/auth/login" -H 'content-type: application/json' -d '{"username":"admin","password":"admin123"}' | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")
echo "ok   sign-in"
AUTH="Authorization: Bearer $TOKEN"
TMP=$(mktemp -d)
cat > "$TMP/records.csv" <<'CSV'
id,text,ward
1,રાજકોટમાં કાલાવડ રોડ પર ત્રણ દિવસથી પાણી નથી આવ્યું અને લોકો ખૂબ પરેશાન છે,
2,Garbage has not been collected near Mavdi Chowk in Rajkot for three days,5
3,रैया रोड पर गड्ढों से लोग परेशान हैं और नगर निगम सुनता नहीं,
CSV
curl -sf -X POST "http://127.0.0.1:$PORT/api/sources/csv/upload" -H "$AUTH" -F "file=@$TMP/records.csv;type=text/csv" | grep -q '"ingested":3' && echo "ok   upload"
for _ in $(seq 1 120); do
  n=$(docker exec -i argus-sandbox-db psql -U polyoculus -d "$DB" -qAt -c "SELECT count(*) FROM analyses")
  [ "$n" = "3" ] && break
  sleep 2
done
[ "$n" = "3" ] && echo "ok   three records analysed by the real models" || { echo "FAILED: analysed $n of 3"; exit 1; }
RID=$(curl -sf -X POST "http://127.0.0.1:$PORT/api/reports/generate" -H "$AUTH" -H 'content-type: application/json' -d '{"period":"weekly"}' -m 280 | python3 -c "import sys,json;print(json.load(sys.stdin)['id'])")
curl -sf -m 120 -H "$AUTH" "http://127.0.0.1:$PORT/api/reports/$RID/download?format=pdf" -o "$TMP/report.pdf"
head -c 5 "$TMP/report.pdf" | grep -q '%PDF' && echo "ok   report rendered to PDF"
pdftotext "$TMP/report.pdf" - | grep -q 'કાલાવડ' && echo "ok   the PDF carries Gujarati text" || { echo "FAILED: no Gujarati in the PDF"; exit 1; }
curl -sf -X POST -m 120 "http://127.0.0.1:$PORT/api/admin/backups/run" -H "$AUTH" | grep -q '"ok":true' && echo "ok   backup taken with the bundled client" || { echo "FAILED: backup"; docker logs "$NAME" | tail -5; exit 1; }
rm -rf "$TMP"
echo "all checks passed"
