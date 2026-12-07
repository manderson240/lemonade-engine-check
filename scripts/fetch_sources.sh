#!/usr/bin/env bash
# Record the GitHub facts the docs cite (state, date, link), so each one has a committed source.
# Needs an authenticated gh. Output: results/published/external-sources.json
set -euo pipefail
cd "$(dirname "$0")/.."
{
  echo '{"fetched_at": "'"$(date -Iseconds)"'", "items": ['
  first=1
  for ref in lemonade-sdk/lemonade:4334 lemonade-sdk/lemonade:4327 ollama/ollama:20180 ollama/ollama:20183; do
    repo=${ref%%:*}; num=${ref##*:}
    [ $first = 1 ] || echo ','
    first=0
    # No titles or bodies: the docs cite state and date from here, and quote a title only next to its link.
    gh api "repos/$repo/issues/$num" --jq "{repo: \"$repo\", number: .number, state: .state, created_at: .created_at, is_pr: (.pull_request != null), url: .html_url}"
  done
  echo ']}'
} > results/published/external-sources.json
python3 -c "import json; d=json.load(open('results/published/external-sources.json')); [print(i['repo'], i['number'], i['state'], i['created_at'][:10], i['url']) for i in d['items']]"
