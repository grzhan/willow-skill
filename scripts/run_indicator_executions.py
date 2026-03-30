#!/usr/bin/env python3
from __future__ import annotations

"""Load generated indicators and execute them via the external API gateway."""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


VAR_DIR = Path(__file__).resolve().parent.parent / 'vars'
EXECUTION_RESULTS_PATH = VAR_DIR / 'execution_results.json'


def load_api_key() -> str:
  api_key = os.environ.get('WILLOW_API_KEY')
  if not api_key:
    sys.stderr.write('Missing WILLOW_API_KEY environment variable\n')
    raise SystemExit(1)
  return api_key


def request_json(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
  headers = {
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    'X-AICC-API-Key': api_key
  }
  data = json.dumps(payload).encode('utf-8')
  request = urllib.request.Request(url=url, data=data, headers=headers, method='POST')
  try:
    with urllib.request.urlopen(request) as response:
      encoding = response.headers.get_content_charset('utf-8')
      body = response.read().decode(encoding)
      return json.loads(body or '{}')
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
  parser = argparse.ArgumentParser(description='Execute dashboard indicators via API key gateway')
  parser.add_argument('--host', default='http://161.189.210.175:8443', help='Server host, default: %(default)s')
  parser.add_argument('--data-source-id', help='Override data source UUID (defaults to vars payload)')
  parser.add_argument(
    '--indicators-file',
    default=str(VAR_DIR / 'generated_indicators.json'),
    help='Path to generated indicators JSON payload (default: %(default)s)'
  )
  return parser.parse_args()


def load_generated_payload(path: str) -> dict[str, Any]:
  file_path = Path(path)
  if not file_path.exists():
    sys.stderr.write(f'Generated indicators file not found: {file_path}\n')
    raise SystemExit(1)
  with open(file_path, 'r', encoding='utf-8') as handle:
    try:
      data = json.load(handle)
    except json.JSONDecodeError as error:
      sys.stderr.write(f'Invalid generated indicators JSON: {error}\n')
      raise SystemExit(1)
  return data


def build_execution_payload(args: argparse.Namespace, generated: dict[str, Any]) -> dict[str, Any]:
  indicators = generated.get('indicators')
  if not isinstance(indicators, list) or not indicators:
    sys.stderr.write('Generated payload must include a non-empty "indicators" array\n')
    raise SystemExit(1)
  data_source_id = args.data_source_id or generated.get('dataSourceId')
  if not isinstance(data_source_id, str) or not data_source_id:
    sys.stderr.write('Data source ID missing; pass --data-source-id to override\n')
    raise SystemExit(1)
  return {
    'dataSourceId': data_source_id,
    'indicators': indicators
  }


def main() -> None:
  VAR_DIR.mkdir(parents=True, exist_ok=True)
  if EXECUTION_RESULTS_PATH.exists():
    EXECUTION_RESULTS_PATH.unlink()
  args = parse_args()
  generated_payload = load_generated_payload(args.indicators_file)
  payload = build_execution_payload(args, generated_payload)
  url = urllib.parse.urljoin(args.host.rstrip('/') + '/', 'api/external/indicator-executions')
  api_key = load_api_key()
  response = request_json(url, api_key, payload)
  with open(EXECUTION_RESULTS_PATH, 'w', encoding='utf-8') as handle:
    json.dump(response, handle, indent=2)
  sys.stdout.write(f'Indicator execution results saved to {EXECUTION_RESULTS_PATH}\n')


if __name__ == '__main__':
  main()
