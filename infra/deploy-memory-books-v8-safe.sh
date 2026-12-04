#!/usr/bin/env bash
# Reverie v8 Memory Books: patch only the deployed results Lambda module and add one JWT route.
# Does not touch journal data, S3 PDFs, renderer, Cognito, or infrastructure provisioning.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
if [[ "${CONFIRM_MEMORY_BOOKS_V8:-}" != YES ]]; then
  echo 'Set CONFIRM_MEMORY_BOOKS_V8=YES after reviewing this script.' >&2; exit 1
fi
for command in aws curl python3; do command -v "$command" >/dev/null || { echo "Missing ${command}" >&2; exit 1; }; done
for env_file in infra/.resource-ids.env infra/.part2-resource-ids.env infra/.phase3-resource-ids.env infra/.cognito.env infra/.auth-api.env; do
  [[ -f "$env_file" ]] && source "$env_file"
done
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}" AWS_PAGER=""
: "${AWS_ACCOUNT:?}" "${AWS_REGION:?}" "${RESULT_FUNC:?}" "${API_ID:?}" "${AUTHORIZER_ID:?}"
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$AWS_ACCOUNT" ]] || { echo 'Wrong AWS account; refusing' >&2; exit 1; }
python3 -m py_compile infra/lambda/auth_results.py infra/patch-memory-books-v8-live-zip.py
BACKUP="$(mktemp -d "${HOME}/reverie-v8-memory-books-backup-XXXXXXXX")"
chmod 700 "$BACKUP"
trap 'echo "Rollback backups: $BACKUP"' EXIT
printf 'Backing up current Lambda and API configuration to: %s\n' "$BACKUP"
aws lambda get-function --function-name "$RESULT_FUNC" > "$BACKUP/results-before.json"
aws apigatewayv2 get-routes --api-id "$API_ID" > "$BACKUP/routes-before.json"
aws apigatewayv2 get-api --api-id "$API_ID" > "$BACKUP/api-before.json"
aws apigatewayv2 get-stages --api-id "$API_ID" > "$BACKUP/stages-before.json"
python3 - "$BACKUP" "$AUTHORIZER_ID" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1]); expected_auth=sys.argv[2]
config=json.loads((p/'results-before.json').read_text())['Configuration']
if config.get('PackageType')!='Zip' or config.get('Handler')!='auth_results.handler':
    raise SystemExit('STOP: unexpected results Lambda packaging/handler')
api=json.loads((p/'api-before.json').read_text())
methods=(api.get('CorsConfiguration') or {}).get('AllowMethods',[])
if methods and 'PATCH' not in methods:
    raise SystemExit('STOP: API CORS does not allow PATCH. Review CORS before deployment.')
routes={item['RouteKey']:item for item in json.loads((p/'routes-before.json').read_text()).get('Items',[])}
get_route=routes.get('GET /memory-books/{book_id}/exports/{revision}')
if not get_route or get_route.get('AuthorizationType')!='JWT' or get_route.get('AuthorizerId')!=expected_auth or not get_route.get('Target'):
    raise SystemExit('STOP: expected owner-protected results integration missing')
new_route=routes.get('PATCH /memory-books/{book_id}')
if new_route and (new_route.get('Target')!=get_route['Target'] or new_route.get('AuthorizationType')!='JWT' or new_route.get('AuthorizerId')!=expected_auth):
    raise SystemExit('STOP: existing PATCH route differs from expected protected integration')
(p/'route-plan.json').write_text(json.dumps({'target':get_route['Target'],'route_exists':bool(new_route)}))
print('API JWT authorization, route integration and CORS preflight passed.')
for stage in json.loads((p/'stages-before.json').read_text()).get('Items',[]):
    if not stage.get('AutoDeploy'):
        raise SystemExit('STOP: API stage does not auto-deploy routes; review how to publish routes manually.')
PY
URL="$(python3 - "$BACKUP/results-before.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))['Code']['Location'])
PY
)"
curl --fail --silent --show-error --location "$URL" --output "$BACKUP/results-before.zip"
python3 infra/patch-memory-books-v8-live-zip.py "$BACKUP/results-before.zip" "$BACKUP/results-after.zip" | tee "$BACKUP/patch-summary.txt"
if grep -q '^status: patched' "$BACKUP/patch-summary.txt"; then
  REV="$(python3 - "$BACKUP/results-before.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))['Configuration']['RevisionId'])
PY
)"
  echo 'Updating only auth_results.py inside the existing results Lambda ZIP (revision-guarded)...'
  aws lambda update-function-code --function-name "$RESULT_FUNC" --revision-id "$REV" --zip-file "fileb://${BACKUP}/results-after.zip" > "$BACKUP/results-updated.json"
  aws lambda wait function-updated-v2 --function-name "$RESULT_FUNC"
else
  echo 'Results Lambda already contains the rename/filename feature; skipping code upload.'
fi
ROUTE_EXISTS="$(python3 - "$BACKUP/route-plan.json" <<'PY'
import json,sys
print('yes' if json.load(open(sys.argv[1]))['route_exists'] else 'no')
PY
)"
if [[ "$ROUTE_EXISTS" == no ]]; then
  SID='AllowMemoryBooksPatchCollectionTitleV8'
  if aws lambda get-policy --function-name "$RESULT_FUNC" --query Policy --output text > "$BACKUP/results-policy.json" 2>/dev/null; then
    HAS_POLICY="$(python3 - "$BACKUP/results-policy.json" "$SID" <<'PY'
import json,sys
policy=json.loads(open(sys.argv[1]).read())
print('yes' if any(s.get('Sid')==sys.argv[2] for s in policy.get('Statement',[])) else 'no')
PY
)"
  else HAS_POLICY=no; fi
  if [[ "$HAS_POLICY" == no ]]; then
    aws lambda add-permission --function-name "$RESULT_FUNC" --statement-id "$SID" \
      --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
      --source-arn "arn:aws:execute-api:${AWS_REGION}:${AWS_ACCOUNT}:${API_ID}/*/PATCH/memory-books/*" >/dev/null
  fi
  TARGET="$(python3 - "$BACKUP/route-plan.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))['target'])
PY
)"
  aws apigatewayv2 create-route --api-id "$API_ID" \
    --route-key 'PATCH /memory-books/{book_id}' --target "$TARGET" \
    --authorization-type JWT --authorizer-id "$AUTHORIZER_ID" > "$BACKUP/route-created.json"
  echo 'New JWT-protected PATCH route created.'
else
  echo 'JWT-protected PATCH route already exists.'
fi
echo 'SUCCESS: Memory Books v8 backend deployed. Next, build and deploy frontend separately.'
