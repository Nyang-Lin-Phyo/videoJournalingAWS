#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
source_dir="${REVERIE_FONT_DIR:-/usr/share/fonts/truetype/dejavu}"
fonts=(DejaVuSerif.ttf DejaVuSerif-Bold.ttf DejaVuSerif-Italic.ttf)
for name in "${fonts[@]}"; do
  [[ -s "$source_dir/$name" ]] || { echo "Missing $source_dir/$name. On Ubuntu: sudo apt-get install fonts-dejavu-core fonts-dejavu-extra" >&2; exit 1; }
done
license="${REVERIE_FONT_LICENSE:-/usr/share/doc/fonts-dejavu-core/copyright}"
[[ -s "$license" ]] || { echo "Missing DejaVu license: $license" >&2; exit 1; }
for target in apps/web/public/journal-fonts infra/lambda/journal-fonts; do
  mkdir -p "$target"
  for name in "${fonts[@]}"; do cp "$source_dir/$name" "$target/$name"; done
  cp "$license" "$target/LICENSE.txt"
done
for name in "${fonts[@]}"; do cmp "apps/web/public/journal-fonts/$name" "infra/lambda/journal-fonts/$name"; done
printf 'Prepared matching journal fonts for web and renderer.\n'
