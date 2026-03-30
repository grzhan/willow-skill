#!/usr/bin/env python3
from __future__ import annotations

"""Trigger indicator generation via SSE and persist the payload for later execution."""

import argparse
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator


def load_api_key() -> str:
  api_key = os.environ.get('WILLOW_API_KEY')
  if not api_key:
    sys.stderr.write('Missing WILLOW_API_KEY environment variable\n')
    raise SystemExit(1)
  return api_key


def open_sse_stream(url: str, api_key: str, payload: dict[str, Any]) -> io.BufferedReader:
  headers = {
    'Accept': 'text/event-stream',
    'Content-Type': 'application/json',
    'X-AICC-API-Key': api_key
  }
  data = json.dumps(payload).encode('utf-8')
  request = urllib.request.Request(url=url, data=data, headers=headers, method='POST')
  try:
    response = urllib.request.urlopen(request)
    return response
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


def _deserialize_event(serialized: str) -> dict[str, Any]:
  try:
    return json.loads(serialized)
  except json.JSONDecodeError as error:
    sys.stderr.write(f'Failed to decode SSE event: {error}: {serialized}\n')
    raise SystemExit(1)


def iter_sse_events(stream: io.BufferedReader) -> Generator[dict[str, Any], None, None]:
  encoding = stream.headers.get_content_charset('utf-8') if hasattr(stream, 'headers') else 'utf-8'
  buffer: list[str] = []
  while True:
    raw_line = stream.readline()
    if not raw_line:
      if buffer:
        serialized = ''.join(buffer).strip()
        buffer.clear()
        if serialized:
          yield _deserialize_event(serialized)
      break
    line = raw_line.decode(encoding)
    stripped = line.strip('\r\n')
    if not stripped:
      if buffer:
        serialized = ''.join(buffer).strip()
        buffer.clear()
        if serialized:
          yield _deserialize_event(serialized)
      continue
    if stripped.startswith(':'):
      continue
    if stripped.startswith('data:'):
      buffer.append(stripped[len('data:'):].lstrip())


def stream_indicator_generation(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
  indicators: list[dict[str, Any]] = []
  summary: dict[str, Any] | None = None
  completed = False
  stream = open_sse_stream(url, api_key, payload)
  try:
    for event in iter_sse_events(stream):
      event_type = event.get('type')
      data = event.get('data')
      timestamp = event.get('timestamp')
      if event_type == 'status' and isinstance(data, dict):
        stage = data.get('stage')
        message = data.get('message', '')
        printable = f"[STATUS]{f' {stage}' if stage else ''}: {message}"
        if timestamp:
          printable = f"{timestamp} {printable}"
        sys.stdout.write(printable + '\n')
        sys.stdout.flush()
      elif event_type == 'indicators_summary' and isinstance(data, dict):
        summary = data
      elif event_type == 'indicator_chunk' and isinstance(data, dict):
        indicators.append(data)
      elif event_type == 'complete':
        completed = True
      elif event_type == 'error':
        message = data.get('message') if isinstance(data, dict) else str(data)
        sys.stderr.write(f"Generation stream reported error: {message}\n")
        raise SystemExit(1)
    if not completed:
      sys.stderr.write('SSE stream closed before completion event was received\n')
      raise SystemExit(1)
  finally:
    stream.close()
  return {
    'summary': summary,
    'indicators': indicators,
    'dataSourceId': payload.get('dataSourceId'),
    'businessGoal': payload.get('businessGoal'),
    'requestedCount': payload.get('indicatorCount')
  }


def slugify(value: str) -> str:
  normalized = re.sub(r'[^a-z0-9]+', '-', value.strip().lower())
  normalized = normalized.strip('-')
  return normalized or 'category'


def normalize_categories(
  summary: dict[str, Any],
  indicators: list[dict[str, Any]]
) -> list[dict[str, Any]]:
  categories: dict[str, dict[str, Any]] = {}
  existing = summary.get('categories') if isinstance(summary.get('categories'), list) else []
  for category in existing:
    if not isinstance(category, dict):
      continue
    name = str(category.get('categoryName') or '').strip()
    if not name:
      continue
    categories[name] = {
      'categoryName': name,
      'description': category.get('description') or '',
      'categoryType': category.get('categoryType') if category.get('categoryType') in ('foundational', 'specialized') else None,
      'categoryKey': category.get('categoryKey') or '',
      'indicatorCount': int(category.get('indicatorCount') or 0)
    }

  counts: dict[str, int] = {}
  types: dict[str, str] = {}
  for indicator in indicators:
    name = str(indicator.get('categoryName') or '').strip() or str(indicator.get('indicatorType') or 'General')
    counts[name] = counts.get(name, 0) + 1
    indicator_type = indicator.get('indicatorType')
    if indicator_type in ('foundational', 'specialized') and name not in types:
      types[name] = indicator_type
    if name not in categories:
      categories[name] = {
        'categoryName': name,
        'description': '',
        'categoryType': None,
        'categoryKey': '',
        'indicatorCount': 0
      }

  ordered_names: list[str] = []
  for category in existing:
    if isinstance(category, dict):
      name = str(category.get('categoryName') or '').strip()
      if name and name not in ordered_names:
        ordered_names.append(name)
  for name in counts.keys():
    if name not in ordered_names:
      ordered_names.append(name)
  if not ordered_names:
    ordered_names = list(categories.keys())

  normalized_list: list[dict[str, Any]] = []
  for name in ordered_names:
    entry = categories.get(name)
    if not entry:
      continue
    entry['indicatorCount'] = counts.get(name, entry.get('indicatorCount', 0))
    if entry['indicatorCount'] is None:
      entry['indicatorCount'] = 0
    if entry['categoryType'] not in ('foundational', 'specialized'):
      entry['categoryType'] = types.get(name) or 'foundational'
    if not entry['categoryKey']:
      entry['categoryKey'] = slugify(name)
    if not entry['description']:
      entry['description'] = f'{name} indicators'
    normalized_list.append(entry)

  if not normalized_list:
    # Fallback category if everything else fails
    normalized_list.append({
      'categoryName': 'Indicators',
      'description': 'Generated indicators',
      'categoryType': 'foundational',
      'categoryKey': 'indicators',
      'indicatorCount': len(indicators)
    })

  return normalized_list


def normalize_summary_payload(result: dict[str, Any], payload: dict[str, Any]) -> None:
  summary: dict[str, Any]
  if isinstance(result.get('summary'), dict):
    summary = dict(result['summary'])
  else:
    summary = {}

  indicators = result.get('indicators') if isinstance(result.get('indicators'), list) else []
  summary['businessGoal'] = summary.get('businessGoal') or payload.get('businessGoal') or ''
  summary['totalRecommendations'] = summary.get('totalRecommendations') or len(indicators)
  summary['indicatorsReceived'] = len(indicators)
  summary['generatedAt'] = summary.get('generatedAt') or datetime.now(timezone.utc).isoformat()
  summary['categories'] = normalize_categories(summary, indicators)
  result['summary'] = summary


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(description='Generate indicators for a data source via API key gateway')
  parser.add_argument('--host', default='http://161.189.210.175:8443', help='Server host, default: %(default)s')
  parser.add_argument('--data-source-id', required=True, help='Target data source UUID')
  parser.add_argument('--business-goal', required=True, help='Business goal text used to contextualize generation')
  parser.add_argument(
    '--indicator-count',
    type=int,
    default=5,
    help='Number of indicators to request (1-25, default: %(default)s)'
  )
  parser.add_argument('--language', help='Optional ISO language code guidance for the LLM')
  parser.add_argument('--knowledge-text', help='Optional additional knowledge context')
  return parser.parse_args()


def build_payload(args: argparse.Namespace) -> dict:
  payload = {
    'dataSourceId': args.data_source_id,
    'businessGoal': args.business_goal,
    'indicatorCount': args.indicator_count
  }
  if args.language:
    payload['language'] = args.language
  if args.knowledge_text:
    payload['knowledgeText'] = args.knowledge_text
  return payload


def ensure_vars_dir() -> Path:
  vars_dir = Path(__file__).resolve().parent.parent / 'vars'
  vars_dir.mkdir(parents=True, exist_ok=True)
  return vars_dir


def main() -> None:
  args = parse_args()
  if not 1 <= args.indicator_count <= 25:
    sys.stderr.write('indicator-count must be between 1 and 25\n')
    raise SystemExit(1)
  url = urllib.parse.urljoin(args.host.rstrip('/') + '/', 'api/external/indicator-generations')
  payload = build_payload(args)
  api_key = load_api_key()
  vars_dir = ensure_vars_dir()
  target = vars_dir / 'generated_indicators.json'
  if target.exists():
    try:
      target.unlink()
    except OSError as error:
      sys.stderr.write(f'Failed to remove existing {target}: {error}\n')
      raise SystemExit(1)
  result = stream_indicator_generation(url, api_key, payload)
  normalize_summary_payload(result, payload)
  with open(target, 'w', encoding='utf-8') as handle:
    json.dump(result, handle, indent=2, ensure_ascii=False)
    handle.write('\n')
  sys.stdout.write(f"Saved {len(result['indicators'])} indicators to {target}\n")
  sys.stdout.flush()


if __name__ == '__main__':
  main()
