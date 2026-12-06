#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
source infra/.resource-ids.env
for font in DejaVuSerif.ttf DejaVuSerif-Bold.ttf DejaVuSerif-Italic.ttf; do
  if [[ ! -s "apps/web/public/journal-fonts/$font" ]] || ! cmp -s "apps/web/public/journal-fonts/$font" "infra/lambda/journal-fonts/$font"; then
    echo "STOP: Journal fonts missing or mismatched. Run bash infra/prepare-journal-fonts.sh." >&2; exit 1
  fi
done
npm --prefix apps/web run build
aws s3 sync apps/web/dist/ "s3://${SITE_BUCKET}/" --delete
printf '\nOpen website: %s\n' "$SITE_URL"
