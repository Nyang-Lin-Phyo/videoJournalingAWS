#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
for f in infra/.resource-ids.env infra/.part2-resource-ids.env infra/.phase3-resource-ids.env; do
  if [[ -f "$f" ]]; then source "$f"; fi
done
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}" AWS_PAGER=""
export RESULT_FUNC
python3 infra/deploy-memory-renderer-decimal-safe.py
