"""Resolve local tool paths without opening research data or executing tools."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys


TOOL_KEYS = {'collect_python', 'asr_python', 'ffmpeg', 'ffprobe'}
MODEL_KEYS = {'sensevoice', 'vad', 'faster_whisper'}


def local_path(value, base):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('路径必须是非空字符串')
    if '\x00' in value or '\n' in value or '\r' in value:
        raise ValueError('路径不能包含控制字符')
    path = Path(value).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def entry(path, directory=False, source='config'):
    if path is None:
        return {'path': None, 'exists': False, 'source': source}
    path = Path(path).resolve()
    return {'path': str(path), 'exists': path.is_dir() if directory else path.is_file(),
            'source': source}


def python_in(root):
    for relative in ('Scripts/python.exe', 'bin/python'):
        candidate = root / relative
        if candidate.is_file():
            return candidate.resolve()
    return None


def resolve_environment(config=None, *, cwd=None, environ=None):
    cwd = Path(cwd or Path.cwd()).resolve()
    environ = os.environ if environ is None else environ
    chosen = os.fspath(config) if config is not None else environ.get('VIDEO_RESEARCH_CONFIG')
    default = cwd / 'video-research.local.json'
    config_path = local_path(chosen, cwd) if chosen is not None else (default if default.is_file() else None)
    data = {}
    if config_path is not None:
        data = json.loads(config_path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict) or set(data) - {'tools', 'models', 'libraries'}:
            raise ValueError('本机配置仅接受 tools、models、libraries 字段')
    base = config_path.parent if config_path else cwd
    for key, allowed in (('tools', TOOL_KEYS), ('models', MODEL_KEYS)):
        section = data.get(key, {})
        if not isinstance(section, dict) or set(section) - allowed:
            raise ValueError(f'{key} 字段或路径名称无效')
        for value in section.values():
            local_path(value, base)

    discovered_python = (python_in(cwd / '.venv') or python_in(cwd / '.video-tools/.venv')
                         or Path(sys.executable).resolve())
    tools = {}
    for key in sorted(TOOL_KEYS):
        if key in data.get('tools', {}):
            tools[key] = entry(local_path(data['tools'][key], base))
        else:
            path = discovered_python if key.endswith('_python') else shutil.which(key, path=environ.get('PATH', ''))
            tools[key] = entry(path, source='discovered')
    models = {key: entry(local_path(value, base), directory=True)
              for key, value in data.get('models', {}).items()}
    libraries = data.get('libraries', [])
    if not isinstance(libraries, list):
        raise ValueError('libraries 必须是数组')
    resolved, names = [], set()
    for library in libraries:
        if not isinstance(library, dict):
            raise ValueError('资料来源必须是对象')
        kind = 'root' if 'root' in library else 'report'
        name = library.get('name')
        if (not isinstance(name, str) or not name.strip() or name in names
                or set(library) != {'name', kind}):
            raise ValueError('资料来源须有唯一 name，且只提供 root 或 report 之一')
        names.add(name)
        resolved.append({'name': name, kind: str(local_path(library[kind], base))})
    return {'config': str(config_path) if config_path else None, 'tools': tools,
            'models': models, 'libraries': resolved}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', help='Local JSON outside the distributed Skill')
    args = parser.parse_args()
    try:
        result = resolve_environment(args.config)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'配置错误：{exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
