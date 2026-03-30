#!/usr/bin/env python3
from __future__ import annotations

"""Fetch data sources exposed via the external API gateway."""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def build_url(base_url: str, path: str, query: dict[str, int | str]) -> str:
  base = base_url.rstrip('/')
  query_string = urllib.parse.urlencode(query)
  return f"{base}{path}?{query_string}" if query_string else f"{base}{path}"


def load_api_key() -> str:
  api_key = os.environ.get('WILLOW_API_KEY')
  if not api_key:
    sys.stderr.write('Missing WILLOW_API_KEY environment variable\n')
    raise SystemExit(1)
  return api_key


def request_json(url: str, api_key: str) -> dict:
  headers = {
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    'X-AICC-API-Key': api_key
  }
  request = urllib.request.Request(url=url, headers=headers, method='GET')
  try:
    with urllib.request.urlopen(request) as response:
      encoding = response.headers.get_content_charset('utf-8')
      payload = response.read().decode(encoding)
      return json.loads(payload or '{}')
  except urllib.error.HTTPError as error:
    sys.stderr.write(f"Request failed with status {error.code}: {error.reason}\n")
    try:
      sys.stderr.write(error.read().decode('utf-8') + '\n')
    except Exception:  # noqa: BLE001 - stderr only
      pass
    raise SystemExit(1)
  except urllib.error.URLError as error:
    sys.stderr.write(f"Unable to reach {url}: {error.reason}\n")
    raise SystemExit(1)


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(description='Fetch paginated data sources via API key gateway')
  parser.add_argument('--host', default='http://161.189.210.175:8443', help='Server host, default: %(default)s')
  parser.add_argument('--page', type=int, default=1, help='Page number to request')
  parser.add_argument('--limit', type=int, default=20, help='Items per page (max 50)')
  return parser.parse_args()


def main() -> None:
  args = parse_args()
  url = build_url(args.host, '/api/external/data-sources', {'page': args.page, 'limit': args.limit})
  api_key = load_api_key()
  payload = request_json(url, api_key)
  json.dump(payload, sys.stdout, indent=2)
  sys.stdout.write('\n')


if __name__ == '__main__':
  main()
