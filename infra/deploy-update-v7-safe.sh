#!/usr/bin/env bash
# Reverie v7 deployment: update only the changed Python code in two existing ZIP Lambdas.
# Does not rebuild WeasyPrint, change DynamoDB/S3 journal data, or delete assets.
set -Eeuo pipefail
cd "$(dirname "$0")"  # overridden below if copied into infra/
if [[ -d ../infra && -f ../infra/lambda/auth_results.py ]]; then cd ..; fi
if [[ ! -f infra/lambda/auth_results.py ]]; then
  echo 'Run from the project root or place this script in infra/.' >&2; exit 1
fi
source infra/.resource-ids.env
source infra/.part2-resource-ids.env
source infra/.phase3-resource-ids.env
[[ -f infra/.cognito.env ]] && source infra/.cognito.env
[[ -f infra/.auth-api.env ]] && source infra/.auth-api.env
[[ -f infra/.auth-hosting.env ]] && source infra/.auth-hosting.env
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}" AWS_PAGER=""
: "${AWS_ACCOUNT:?}" "${AWS_REGION:?}" "${RESULT_FUNC:?}" "${API_ID:?}" "${AUTHORIZER_ID:?}"
RENDERER_FUNC="${MEMORY_RENDERER_ARN:-${MEMORY_RENDERER_NAME:-reverie-memory-renderer-${AWS_ACCOUNT}}}"
if [[ "${CONFIRM_REVERIE_V7:-}" != YES ]]; then
  echo 'Set CONFIRM_REVERIE_V7=YES to deploy after reviewing this script.' >&2; exit 1
fi
for program in aws curl python3 git; do command -v "$program" >/dev/null || { echo "Missing $program" >&2; exit 1; }; done
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$AWS_ACCOUNT" ]] || {
  echo 'AWS account mismatch; refusing.' >&2; exit 1;
}
# This exact v7 merge is present in the uploaded repository.
git merge-base --is-ancestor 4fe86e359bb3cb1bf447445c06e6906ae7c77b53 HEAD || {
  echo 'Local git history does not contain v7 merge 4fe86e3; first update your project from the new version.' >&2; exit 1;
}
if grep -Fq "'revision': next_revision, 'blocks': blocks, 'highlightPage': body['highlightPage'], 'templateId': template_id}" infra/lambda/auth_results.py; then
  echo 'Undefined template_id bug still present in auth_results.py. Fix it before deployment.' >&2; exit 1
fi
python3 -m py_compile infra/lambda/auth_results.py infra/lambda/memory_export_worker.py
BACKUP="$(mktemp -d "${HOME}/reverie-v7-deploy-backup-XXXXXXXX")"
chmod 700 "$BACKUP"
trap 'echo "Saved Lambda rollback copies and deployment metadata in: $BACKUP"' EXIT
echo "Backup: $BACKUP"
for item in results renderer; do
  if [[ "$item" == results ]]; then name="$RESULT_FUNC"; else name="$RENDERER_FUNC"; fi
  aws lambda get-function --function-name "$name" --output json > "$BACKUP/${item}-before.json"
  url="$(python3 - "$BACKUP/${item}-before.json" <<'PY'
import json,sys
x=json.load(open(sys.argv[1])); c=x['Configuration']
if c.get('PackageType')!='Zip': raise SystemExit('Expected existing ZIP Lambda; refusing')
expected='auth_results.handler' if 'results-before' in sys.argv[1] else 'memory_export_worker.handler'
if c.get('Handler')!=expected: raise SystemExit('Unexpected Lambda handler; refusing: '+str(c.get('Handler')))
print(x['Code']['Location'])
PY
)"
  curl --fail --silent --show-error --location "$url" --output "$BACKUP/${item}-before.zip"
done
# Preflight: expected live source must match v6 (first parent of v7) or v7 already.
# Preserve every unrelated live ZIP file, module, metadata, and Lambda configuration.
python3 - "$BACKUP" <<'PY'
import ast, hashlib, json, subprocess, sys, zipfile
from pathlib import Path
folder=Path(sys.argv[1]); baseline='4fe86e359bb3cb1bf447445c06e6906ae7c77b53^1'
def norm(raw): return raw.replace(b'\r\n',b'\n')
def digest(raw): return hashlib.sha256(norm(raw)).hexdigest()
manifest={}
for kind, filename in [('renderer','memory_export_worker.py'),('results','auth_results.py')]:
    live_file=folder/f'{kind}-before.zip'; new_src=Path('infra/lambda')/filename
    with zipfile.ZipFile(live_file) as z:
        if filename not in z.namelist(): raise SystemExit(f'Missing {filename} in deployed {kind} Lambda ZIP')
        old=z.read(filename)
    previous=subprocess.check_output(['git','show',f'{baseline}:infra/lambda/{filename}'])
    update=new_src.read_bytes()
    ast.parse(update.decode('utf-8-sig'))
    if digest(old)==digest(update): status='already-current'
    elif digest(old)==digest(previous): status='upgrade'
    else: raise SystemExit(f'STOP: deployed {filename} differs from v6 baseline AND v7 target. Do not overwrite newer live code. Backups in {folder}')
    if kind=='results' and b"'revision': next_revision, 'blocks': blocks, 'highlightPage': body['highlightPage'], 'templateId': template_id}" in update:
        raise SystemExit('Undefined template_id bug has not been fixed')
    dest=folder/f'{kind}-after.zip'
    with zipfile.ZipFile(live_file,'r') as src,zipfile.ZipFile(dest,'w') as out:
        for info in src.infolist():
            data=update if info.filename==filename else src.read(info.filename)
            out.writestr(info,data)
    with zipfile.ZipFile(dest) as z:
        assert z.read(filename)==update
    manifest[kind]={'status':status,'module':filename,'old_normalized_sha256':digest(old),'new_normalized_sha256':digest(update),
                    'revision':json.loads((folder/f'{kind}-before.json').read_text())['Configuration']['RevisionId']}
    print(f'{kind}: {status}; every other deployed ZIP entry preserved')
(folder/'deployment-plan.json').write_text(json.dumps(manifest,indent=2))
PY
# Route preflight before changing Lambda code.
aws apigatewayv2 get-routes --api-id "$API_ID" --output json > "$BACKUP/api-routes-before.json"
python3 - "$BACKUP/api-routes-before.json" "$AUTHORIZER_ID" "$BACKUP/api-route-plan.json" <<'PY'
import json,sys
routes={x['RouteKey']:x for x in json.load(open(sys.argv[1]))['Items']}
for key in ('GET /uploads/{upload_id}/result','GET /memory-books/{book_id}/exports/{revision}'):
    obj=routes.get(key)
    if not obj or obj.get('AuthorizationType')!='JWT' or obj.get('AuthorizerId')!=sys.argv[2] or not obj.get('Target'):
        raise SystemExit(f'STOP: expected JWT-protected integration missing: {key}')
target=routes['GET /memory-books/{book_id}/exports/{revision}']['Target']
if target!=routes['GET /uploads/{upload_id}/result']['Target']:
    raise SystemExit('STOP: results and memory routes use different integrations; review manually')
key='DELETE /memory-books/{book_id}/exports/{revision}'
existing=routes.get(key)
if existing and (existing.get('AuthorizationType')!='JWT' or existing.get('AuthorizerId')!=sys.argv[2] or existing.get('Target')!=target):
    raise SystemExit('STOP: existing DELETE PDF route differs from expected JWT integration')
json.dump({'target':target,'route_exists':bool(existing)},open(sys.argv[3],'w'))
print('API route preflight passed:', 'DELETE route already exists' if existing else 'DELETE route will be added')
PY
# Commit renderer first: new renderer accepts old snapshots; new API expects new renderer.
for item in renderer results; do
  status="$(python3 - "$BACKUP/deployment-plan.json" "$item" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))[sys.argv[2]]['status'])
PY
)"
  if [[ "$status" == already-current ]]; then echo "$item already deployed; skipping"; continue; fi
  if [[ "$item" == renderer ]]; then name="$RENDERER_FUNC"; else name="$RESULT_FUNC"; fi
  revision="$(python3 - "$BACKUP/deployment-plan.json" "$item" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))[sys.argv[2]]['revision'])
PY
)"
  echo "Updating $item Lambda code (revision-guarded)..."
  aws lambda update-function-code --function-name "$name" --revision-id "$revision" \
    --zip-file "fileb://${BACKUP}/${item}-after.zip" > "$BACKUP/${item}-update.json"
  aws lambda wait function-updated-v2 --function-name "$name"
done
# Add only the one new authenticated route. Do not recreate routes, IAM roles, buckets, or tables.
route_exists="$(python3 - "$BACKUP/api-route-plan.json" <<'PY'
import json,sys
print('true' if json.load(open(sys.argv[1]))['route_exists'] else 'false')
PY
)"
if [[ "$route_exists" == false ]]; then
  sid='AllowMemoryBooksDELETEmemorybooksbookidexportsrevision'
  if aws lambda get-policy --function-name "$RESULT_FUNC" --query Policy --output text > "$BACKUP/results-lambda-policy.json" 2>/dev/null; then
    has_permission="$(python3 - "$BACKUP/results-lambda-policy.json" "$sid" <<'PY'
import json,sys
s=json.loads(open(sys.argv[1]).read())
print('true' if any(x.get('Sid')==sys.argv[2] for x in s.get('Statement',[])) else 'false')
PY
)"
  else has_permission=false; fi
  if [[ "$has_permission" == false ]]; then
    aws lambda add-permission --function-name "$RESULT_FUNC" --statement-id "$sid" \
      --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
      --source-arn "arn:aws:execute-api:${AWS_REGION}:${AWS_ACCOUNT}:${API_ID}/*/DELETE/memory-books/*/exports/*" >/dev/null
  fi
  target="$(python3 - "$BACKUP/api-route-plan.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))['target'])
PY
)"
  aws apigatewayv2 create-route --api-id "$API_ID" \
    --route-key 'DELETE /memory-books/{book_id}/exports/{revision}' \
    --target "$target" --authorization-type JWT --authorizer-id "$AUTHORIZER_ID" >/dev/null
fi
echo 'SUCCESS: targeted backend update deployed. Review the new Memory Books UI next, then deploy frontend separately.'
