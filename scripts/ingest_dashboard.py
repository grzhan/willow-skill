#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_INDICATORS_FILE = Path(__file__).resolve().parent.parent / 'vars' / 'generated_indicators.json'


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(
    description='Create a dashboard via the external API using generated indicators'
  )
  parser.add_argument('--host', default='http://161.189.210.175:8443', help='Server host, default: %(default)s')
  parser.add_argument('--name', required=True, help='Dashboard name to create')
  parser.add_argument('--data-source-id', required=True, help='Target data source UUID')
  parser.add_argument(
    '--indicators-file',
    default=str(DEFAULT_INDICATORS_FILE),
    help='Path to generated indicators JSON, default: %(default)s'
  )
  return parser.parse_args()


def load_api_key() -> str:
  api_key = os.environ.get('WILLOW_API_KEY')
  if not api_key:
    sys.stderr.write('Missing WILLOW_API_KEY environment variable\n')
    raise SystemExit(1)
  return api_key


def resolve_file(path_str: str) -> Path:
  path = Path(path_str).expanduser()
  if not path.is_absolute():
    path = Path.cwd() / path
  return path


def load_generated_content(file_path: Path, dashboard_name: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
  if not file_path.exists():
    sys.stderr.write(f'Missing generated indicators file: {file_path}\n')
    raise SystemExit(1)
  try:
    with open(file_path, 'r', encoding='utf-8') as handle:
      payload = json.load(handle)
  except json.JSONDecodeError as error:
    sys.stderr.write(f'Failed to parse {file_path}: {error}\n')
    raise SystemExit(1)
  except OSError as error:
    sys.stderr.write(f'Unable to read {file_path}: {error}\n')
    raise SystemExit(1)
  summary = payload.get('summary')
  indicators = payload.get('indicators')
  if not isinstance(summary, dict):
    sys.stderr.write('generated_indicators.json is missing a summary object\n')
    raise SystemExit(1)
  if not isinstance(indicators, list) or not indicators:
    sys.stderr.write('generated_indicators.json is missing indicator definitions\n')
    raise SystemExit(1)
  summary_with_name = {**summary, 'dashboardName': dashboard_name}
  return summary_with_name, indicators


def build_payload(
  args: argparse.Namespace,
  summary: dict[str, Any],
  indicators: list[dict[str, Any]]
) -> dict[str, Any]:
  payload: dict[str, Any] = {
    'name': args.name,
    'dataSourceId': args.data_source_id,
    'summary': summary,
    'indicators': indicators
  }
  return payload


def request_dashboard_creation(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
  data = json.dumps(payload).encode('utf-8')
  headers = {
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    'X-AICC-API-Key': api_key
  }
  request = urllib.request.Request(url=url, data=data, headers=headers, method='POST')
  try:
    with urllib.request.urlopen(request) as response:
      encoding = response.headers.get_content_charset('utf-8')
      body = response.read().decode(encoding)
      return json.loads(body or '{}')
  except urllib.error.HTTPError as error:
    sys.stderr.write(f'Request failed with status {error.code}: {error.reason}\n')
    try:
      sys.stderr.write(error.read().decode('utf-8') + '\n')
    except Exception:  # noqa: BLE001
      pass
    raise SystemExit(1)
  except urllib.error.URLError as error:
    sys.stderr.write(f'Unable to reach {url}: {error.reason}\n')
    raise SystemExit(1)


def extract_dashboard_id(response_payload: dict[str, Any]) -> str:
  dashboard = response_payload.get('dashboard')
  if not isinstance(dashboard, dict):
    sys.stderr.write('Response payload did not include a dashboard object\n')
    raise SystemExit(1)
  dashboard_id = dashboard.get('id')
  if not isinstance(dashboard_id, str):
    sys.stderr.write('Dashboard object did not include an id\n')
    raise SystemExit(1)
  return dashboard_id


def main() -> None:
  args = parse_args()
  indicators_file = resolve_file(args.indicators_file)
  summary, indicators = load_generated_content(indicators_file, args.name)
  payload = build_payload(args, summary, indicators)
  api_key = load_api_key()
  url = urllib.parse.urljoin(args.host.rstrip('/') + '/', 'api/external/dashboards')
  response_payload = request_dashboard_creation(url, api_key, payload)
  dashboard_id = extract_dashboard_id(response_payload)
  sys.stdout.write(f'Created dashboard {dashboard_id}\n')
  sys.stdout.flush()


if __name__ == '__main__':
  main()
