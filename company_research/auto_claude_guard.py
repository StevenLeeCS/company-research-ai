"""Enforce the Claude Code worker's per-company file boundary."""

import json
import os
from pathlib import Path
import sys


def main():
    try:
        event = json.loads(sys.stdin.buffer.read())
        root = Path(os.environ['COMPANY_RESEARCH_WORKSPACE']).resolve()
        outputs = json.loads(os.environ['COMPANY_RESEARCH_OUTPUTS'])
        name = event['tool_name']
        value = event['tool_input']['file_path']
        if not isinstance(value, str) or not value.strip():
            raise ValueError('缺少文件路径')
        path = (root / value).resolve()
        if path.is_relative_to(root):
            if name == 'Read':
                return 0
            if name in ('Write', 'Edit') and path.relative_to(root).as_posix() in outputs:
                return 0
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        pass
    print('Only the company workspace and its two designated research outputs are authorized.', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
