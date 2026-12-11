#!/bin/bash
# Publish the map: tile archives to Cloudflare R2, the page to Cloudflare Pages.
#
# Needs: Node (for npx wrangler), `npx wrangler login` once, and these settings:
#   R2_BUCKET      R2 bucket name                          (default boligkort-tiles)
#   TILE_URL       the bucket's public URL, no trailing /  (r2.dev URL or a custom domain)
#   PAGES_PROJECT  Cloudflare Pages project name           (default boligkort)
# One-time bucket setup: see the "Hosting" section of the README.
# Run from the project root after `make map`.
set -euo pipefail
R2_BUCKET=${R2_BUCKET:-boligkort-tiles}
PAGES_PROJECT=${PAGES_PROJECT:-boligkort}
: "${TILE_URL:?set TILE_URL to the public URL of the bucket, e.g. https://pub-xxxx.r2.dev}"
WRANGLER="npx --yes wrangler@4"

# 1. Tile archives (~240 MB). version.json last, so pages only switch once the new tiles are there.
for f in price price-house price-apt homes; do
  $WRANGLER r2 object put "$R2_BUCKET/$f.pmtiles" --file "site/pmtiles/$f.pmtiles" \
    --content-type application/octet-stream --remote
done
$WRANGLER r2 object put "$R2_BUCKET/version.json" --file site/pmtiles/version.json \
  --content-type application/json --cache-control "no-store" --remote

# 2. The page, pointed at the bucket instead of the local folder.
OUT=build/deploy
rm -rf "$OUT" && mkdir -p "$OUT/data"
sed "s#<meta name=\"tile-base\" content=\"pmtiles/\">#<meta name=\"tile-base\" content=\"$TILE_URL/\">#" \
  site/index.html > "$OUT/index.html"
grep -q "content=\"$TILE_URL/\"" "$OUT/index.html"   # fail if the placeholder was not replaced
cp site/data/accuracy.json "$OUT/data/"
$WRANGLER pages deploy "$OUT" --project-name "$PAGES_PROJECT" --branch main
