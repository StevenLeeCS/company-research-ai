"""Claude Code worker adapter using the operator's local CLI configuration."""

import json
import os
from pathlib import Path
import shlex
import shutil
import sys
from uuid import UUID

from .auto_runtime import CliError, check_command, cli_events, cli_process, failure, read_stderr


TOOLS = ('Read', 'Write', 'Edit', 'WebSearch', 'WebFetch')


def claude_command(explicit=None):
    found = explicit or shutil.which('claude')
    if not found or not (path := Path(found).resolve()).is_file():
        raise ValueError('找不到 Claude Code CLI，请安装 Claude Code 或用 --claude 指定路径')
    if os.name == 'nt' and path.suffix.lower() in ('.cmd', '.bat', '.ps1'):
        package = path.parent / 'node_modules' / '@anthropic-ai' / 'claude-code'
        native = package / 'bin' / 'claude.exe'
        if native.is_file():
            return [str(native)]
        if node := shutil.which('node'):
            for candidate in ('cli.js', 'cli-wrapper.cjs'):
                script = package / candidate
                if script.is_file():
                    return [node, str(script)]
        raise ValueError('找不到 npm 安装下的 Claude Code 启动文件，请用 --claude 指定原生程序')
    return [str(path)]


def guard_settings():
    paths = [Path(sys.executable).resolve().as_posix(), Path(__file__).with_name('auto_claude_guard.py').resolve().as_posix()]
    if os.name == 'nt':
        if any(any(character in path for character in '"%!\n\r$\x60') for path in paths):
            raise ValueError('Claude Code 文件校验程序的路径含 Windows 启动钩子不支持的字符')
        command = f'"{paths[0]}" -I "{paths[1]}"'
    else:
        command = shlex.join([paths[0], '-I', paths[1]])
    return {'hooks': {'PreToolUse': [{'matcher': 'Read|Write|Edit',
                                      'hooks': [{'type': 'command', 'command': command, 'timeout': 15}]}]}}


def session_id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise CliError('protocol', '无法识别 Claude Code 会话 ID') from exc


class ClaudeCode:
    def __init__(self, binary=None):
        self.command = claude_command(binary)

    def check(self):
        flags = ('--print', '--output-format', '--resume', '--settings', '--tools', '--allowedTools',
                 '--setting-sources', '--strict-mcp-config', '--mcp-config', '--permission-mode',
                 '--disable-slash-commands', '--no-chrome')
        return check_command(self.command, ['--help'], flags, 'Claude Code')

    async def invoke(self, folder, prompt, *, work=None, outputs=(), resume=None, schema=None, timeout=240, on_event=None):
        if schema is not None:
            raise CliError('configuration', 'Claude Code 当前用于研究执行端，结构化派单由 Codex 处理')
        resume = session_id(resume) if resume else None
        folder.mkdir(parents=True)
        cwd = work or folder
        args = [*self.command, '--print', '--output-format', 'stream-json', '--verbose', '--permission-mode', 'dontAsk',
                '--setting-sources', 'user', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
                '--disable-slash-commands', '--no-chrome']
        env = None
        if work:
            work = work.resolve()
            if len(outputs) != 2:
                raise CliError('configuration', 'Claude Code 研究阶段需要明确的正文和调研过程输出路径')
            env = dict(os.environ, COMPANY_RESEARCH_WORKSPACE=str(work),
                       COMPANY_RESEARCH_OUTPUTS=json.dumps([path.resolve().relative_to(work).as_posix() for path in outputs]))
            args += ['--settings', json.dumps(guard_settings()), '--tools', ','.join(TOOLS),
                     '--allowedTools', 'Read(./**),Write(./**),Edit(./**),WebSearch,WebFetch']
        else:
            args += ['--tools', '']
        if resume:
            args += ['--resume', resume]

        session, result = None, None
        with (folder / 'events.jsonl').open('w', encoding='utf-8') as log:
            async with cli_process(args, cwd=cwd, folder=folder, prompt=prompt, on_event=on_event,
                                   timeout=timeout, env=env) as process:
                async for event in cli_events(process.stdout):
                    record = None
                    if event.get('type') == 'system' and event.get('subtype') == 'init':
                        session = session_id(event.get('session_id'))
                        if resume and session != resume:
                            raise CliError('protocol', 'Claude Code 返回了不同的会话')
                        update = {'session': session}
                        if isinstance(model := event.get('model'), str):
                            update['model'] = model
                        if on_event:
                            on_event(update)
                        record = {'type': 'session', **update}
                    elif event.get('type') == 'assistant':
                        message = event.get('message')
                        content = message.get('content') if isinstance(message, dict) else None
                        names = [part.get('name') for part in (content if isinstance(content, list) else [])
                                 if isinstance(part, dict) and part.get('type') == 'tool_use' and part.get('name') in TOOLS]
                        if names:
                            record = {'type': 'tools', 'names': names}
                    elif event.get('type') == 'result':
                        result = event
                        denials = event.get('permission_denials')
                        record = {'type': 'result', 'success': not event.get('is_error'),
                                  'subtype': event.get('subtype'),
                                  'permission_denials': len(denials) if isinstance(denials, list) else 0}
                    if record:
                        log.write(json.dumps(record, ensure_ascii=False) + '\n')
                        log.flush()
        if process.returncode or not session or result is None or result.get('is_error'):
            details = str(result.get('result', '')) + '\n' + str(result.get('errors', '')) if result else ''
            raise failure(read_stderr(folder) + '\n' + details, cli='Claude Code')
        if result.get('session_id') and session_id(result['session_id']) != session:
            raise CliError('protocol', 'Claude Code 的结束会话与启动记录不一致')
        return session, str(result.get('result') or '')
