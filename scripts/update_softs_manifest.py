#!/usr/bin/env python3
"""Append new files from configured public MediaFire folders to softs/manifest.json.

This script only appends previously unseen MediaFire quickkeys. It never edits or
removes existing manifest entries. It intentionally does not commit or push; a
scheduled task agent can review the diff and commit it through the saved GitHub
browser session.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request
from typing import Any

API_URL = 'https://www.mediafire.com/api/1.5/folder/get_content.php'
REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_json(path: pathlib.Path) -> Any:
    return json.loads(path.read_text(encoding='utf-8'))


def fetch_json(url: str, timeout: int = 30) -> Any:
    request = urllib.request.Request(url, headers={'User-Agent': 'ChannelEditor-SoftManifestSync/1.0'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def folder_url(key: str, chunk: int = 1) -> str:
    query = urllib.parse.urlencode({
        'folder_key': key,
        'response_format': 'json',
        'content_type': 'files',
        'filter': 'all',
        'order_by': 'name',
        'order_direction': 'asc',
        'chunk': str(chunk),
    })
    return API_URL + '?' + query


def read_folder(key: str, getter=fetch_json) -> list[dict[str, Any]]:
    first = getter(folder_url(key))
    response = first.get('response') or {}
    if response.get('result') != 'Success':
        raise RuntimeError(f"MediaFire API error {response.get('error')}: {response.get('message') or 'unknown error'}")
    content = response.get('folder_content') or {}
    all_files = list(content.get('files') or [])
    chunk = int(content.get('chunk_number') or 1)
    while content.get('more_chunks') == 'yes':
        chunk += 1
        next_payload = getter(folder_url(key, chunk))
        next_response = next_payload.get('response') or {}
        if next_response.get('result') != 'Success':
            raise RuntimeError(f"MediaFire API pagination error {next_response.get('error')}: {next_response.get('message') or 'unknown error'}")
        content = next_response.get('folder_content') or {}
        all_files.extend(content.get('files') or [])
    return all_files


def safe_slug(filename: str, quickkey: str) -> str:
    stem = re.sub(r'[^A-Za-z0-9._-]+', '-', filename).strip('-')[:140]
    return stem or f'{quickkey}.bin'


def collect_new_files(manifest: dict[str, Any], sources: list[dict[str, Any]], getter=fetch_json) -> tuple[int, list[str]]:
    groups = {group['id']: group for group in manifest.get('groups', [])}
    known_ids = {
        item.get('source_id')
        for group in manifest.get('groups', [])
        for item in group.get('files', [])
        if item.get('source_id')
    }
    errors: list[str] = []
    added = 0
    for source in sources:
        if source.get('type') != 'mediafire_folder':
            errors.append(f"{source.get('name', 'unnamed source')}: unsupported source type {source.get('type')!r}")
            continue
        key = str(source.get('key') or '').strip()
        category = str(source.get('category') or '').strip()
        if not key or not category:
            errors.append(f"{source.get('name', 'unnamed source')}: missing folder key or category")
            continue
        try:
            files = read_folder(key, getter)
        except Exception as exc:
            errors.append(f"{source.get('name', key)} ({key}): {exc}")
            continue
        if not files:
            continue
        group = groups.get(category)
        if group is None:
            group = {
                'id': category,
                'name': source.get('category_name') or category,
                'count': 0,
                'files': [],
            }
            manifest.setdefault('groups', []).append(group)
            groups[category] = group
        for item in files:
            filename = str(item.get('filename') or '').strip()
            quickkey = str(item.get('quickkey') or '').strip()
            try:
                size = int(item.get('size') or 0)
            except (TypeError, ValueError):
                size = 0
            if not filename or not quickkey or size <= 0:
                errors.append(f"{source.get('name', key)} ({key}): skipped incomplete file metadata")
                continue
            source_id = 'mediafire:' + quickkey
            if source_id in known_ids:
                continue
            links = item.get('links') or {}
            direct_url = links.get('normal_download')
            if not direct_url:
                direct_url = f'https://www.mediafire.com/file/{quickkey}/{urllib.parse.quote(filename)}/file'
            group['files'].append({
                'name': filename,
                'slug': safe_slug(filename, quickkey),
                'size': size,
                'size_label': f'{size / 1048576:.1f} ميجا',
                'url': direct_url,
                'open_external': True,
                'source_id': source_id,
            })
            known_ids.add(source_id)
            added += 1
    for group in manifest.get('groups', []):
        group['count'] = len(group.get('files') or [])
    manifest['total_files'] = sum(group['count'] for group in manifest.get('groups', []))
    manifest['total_bytes'] = sum(int(item.get('size') or 0) for group in manifest.get('groups', []) for item in group.get('files', []))
    if added:
        manifest['updated_at'] = dt.datetime.now(dt.timezone.utc).date().isoformat()
    return added, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=pathlib.Path, default=REPO_ROOT, help='Repository root (mainly for tests)')
    parser.add_argument('--report', type=pathlib.Path, help='Optional path for the JSON summary (relative to repo root unless absolute)')
    args = parser.parse_args()
    root = args.root.resolve()
    manifest_path = root / 'softs' / 'manifest.json'
    sources_path = root / 'softs' / 'sources.json'
    manifest = load_json(manifest_path)
    source_config = load_json(sources_path)
    sources = source_config.get('sources')
    if not isinstance(sources, list):
        raise SystemExit('softs/sources.json must contain a sources array')
    added, errors = collect_new_files(manifest, sources)
    if added:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    result = {
        'new_files': added,
        'total_files': manifest['total_files'],
        'groups': len(manifest.get('groups', [])),
        'updated_at': manifest.get('updated_at'),
        'source_errors': errors,
    }
    output = json.dumps(result, ensure_ascii=False, indent=2)
    print(output)
    if args.report:
        report_path = args.report if args.report.is_absolute() else root / args.report
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(output + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
