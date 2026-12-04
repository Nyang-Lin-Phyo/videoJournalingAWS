#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source infra/.resource-ids.env
# Optional environment files may define the final auth/account names.
for f in infra/.part2-resource-ids.env infra/.phase3-resource-ids.env; do
  if [[ -f "$f" ]]; then source "$f"; fi
done
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}" AWS_PAGER=''
export AWS_ACCOUNT AWS_REGION RESULT_FUNC RESULT_ROLE UPLOAD_BUCKET JOURNAL_TABLE USER_POOL_ID
python3 infra/deploy-account-delete-async-safe.py
