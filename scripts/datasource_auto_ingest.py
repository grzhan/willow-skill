#!/usr/bin/env python3
from __future__ import annotations

"""Upload a file for auto-ingestion and stream SSE events from the API."""

import argparse
import io
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from uuid import uuid4


DEFAULT_HOST = 'http://161.189.210.175:8443'


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(
    description='Upload a data source file via the auto-ingest SSE endpoint'
  )
  parser.add_argument('--host', default=DEFAULT_HOST, help='Server host, default: %(default)s')
  parser.add_argument('--name', help='Optional data source name override')
  parser.add_argument('--description', help='Optional data source description override')
  parser.add_argument('--language', default='zh-CN', help='Metadata generation language, default: %(default)s')
  parser.add_argument('file', help='Path to the file to upload')
  return parser.parse_args()


def resolve_file(path_str: str) -> Path:
  path = Path(path_str).expanduser()
  if not path.is_absolute():
    path = Path.cwd() / path
  path = path.resolve()
  if not path.exists():
    sys.stderr.write(f'File not found: {path}\n')
    raise SystemExit(1)
  if not path.is_file():
    sys.stderr.write(f'Path is not a regular file: {path}\n')
    raise SystemExit(1)
  return path


def load_api_key() -> str:
  api_key = os.environ.get('WILLOW_API_KEY')
  if not api_key:
    sys.stderr.write('Missing WILLOW_API_KEY environment variable\n')
    raise SystemExit(1)
  return api_key


def build_multipart_payload(
  file_path: Path,
  name: str | None,
  description: str | None,
  language: str
) -> tuple[bytes, str]:
  boundary = uuid4().hex
  buffer = io.BytesIO()

  def write_text_field(field_name: str, value: str) -> None:
    buffer.write(f'--{boundary}\r\n'.encode('utf-8'))
    buffer.write(
      f'Content-Disposition: form-data; name="{field_name}"\r\n\r\n'.encode('utf-8')
    )
    buffer.write(value.encode('utf-8'))
    buffer.write(b'\r\n')

  write_text_field('language', language)

  if name:
    write_text_field('dataSourceName', name)
  if description:
    write_text_field('dataSourceDescription', description)

  filename = file_path.name.replace('"', '\"')
  mime_type, _ = mimetypes.guess_type(filename)
  content_type = mime_type or 'application/octet-stream'

  buffer.write(f'--{boundary}\r\n'.encode('utf-8'))
  buffer.write(
    (
      'Content-Disposition: form-data; name="file"; '
      f'filename="{filename}"\r\n'
    ).encode('utf-8')
  )
  buffer.write(f'Content-Type: {content_type}\r\n\r\n'.encode('utf-8'))
  with file_path.open('rb') as handle:
    while True:
      chunk = handle.read(1024 * 1024)
      if not chunk:
        break
      buffer.write(chunk)
  buffer.write(b'\r\n')
  buffer.write(f'--{boundary}--\r\n'.encode('utf-8'))

  body = buffer.getvalue()
  return body, f'multipart/form-data; boundary={boundary}'


def create_request(url: str, api_key: str, body: bytes, content_type: str) -> urllib.request.Request:
  headers = {
    'Accept': 'text/event-stream',
    'Content-Type': content_type,
    'X-AICC-API-Key': api_key
  }
  return urllib.request.Request(url=url, data=body, headers=headers, method='POST')


def stream_sse(response: urllib.response.addinfourl) -> None:
  encoding = response.headers.get_content_charset('utf-8')
  event_name: str | None = None
  event_id: str | None = None
  data_lines: list[str] = []

  def dispatch_event() -> None:
    nonlocal event_name, event_id, data_lines
    if not data_lines and not event_name and not event_id:
      return
    payload = '\n'.join(data_lines)
    pretty_payload = payload
    if payload:
      try:
        json_payload = json.loads(payload)
        pretty_payload = json.dumps(json_payload, indent=2)
      except json.JSONDecodeError:
        pass
    title = event_name or 'message'
    prefix = f'[{event_id}] ' if event_id else ''
    sys.stdout.write(f"{prefix}{title}\n")
    if pretty_payload:
      sys.stdout.write(f"{pretty_payload}\n")
    sys.stdout.write('\n')
    sys.stdout.flush()
    event_name = None
    event_id = None
    data_lines = []

  while True:
    raw_line = response.readline()
    if raw_line == b'':
      dispatch_event()
      break
    line = raw_line.decode(encoding, errors='replace').rstrip('\r\n')
    if line == '':
      dispatch_event()
      continue
    if line.startswith(':'):
      continue
    field, _, value = line.partition(':')
    value = value.lstrip(' ')
    if field == 'event':
      event_name = value or None
    elif field == 'data':
      data_lines.append(value)
    elif field == 'id':
      event_id = value or None
    # ignore retry and other fields


def request_auto_ingest(url: str, api_key: str, body: bytes, content_type: str) -> None:
  request = create_request(url, api_key, body, content_type)
  try:
    with urllib.request.urlopen(request) as response:  # noqa: S310 - intentional external request
      stream_sse(response)
  except urllib.error.HTTPError as error:
    sys.stderr.write(f'Request failed with status {error.code}: {error.reason}\n')
    try:
      sys.stderr.write(error.read().decode('utf-8') + '\n')
    except Exception:  # noqa: BLE001 - best effort logging
      pass
    raise SystemExit(1)
  except urllib.error.URLError as error:
    sys.stderr.write(f'Unable to reach {url}: {error.reason}\n')
    raise SystemExit(1)


def main() -> None:
  args = parse_args()
  file_path = resolve_file(args.file)
  api_key = load_api_key()
  url = urllib.parse.urljoin(args.host.rstrip('/') + '/', 'api/external/datasource:auto-ingest')
  body, content_type = build_multipart_payload(
    file_path,
    args.name,
    args.description,
    args.language
  )
  try:
    request_auto_ingest(url, api_key, body, content_type)
  except KeyboardInterrupt:
    sys.stderr.write('Aborted by user\n')
    raise SystemExit(130)


if __name__ == '__main__':
  main()
