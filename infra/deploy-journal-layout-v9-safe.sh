#!/usr/bin/env bash
# No provisioning, Docker, S3 mutation or CloudFront invalidation.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
for f in infra/.resource-ids.env infra/.part2-resource-ids.env infra/.phase3-resource-ids.env infra/.cognito.env infra/.auth-api.env; do
  if [[ -f "$f" ]]; then source "$f"; fi
done
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}" AWS_PAGER=""
python3 infra/deploy-journal-layout-v9-safe.py
