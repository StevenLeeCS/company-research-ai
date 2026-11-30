"""Shared CLI process handling and the Codex adapter."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
import uuid


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def replace(source, destination):
    for attempt in range(6):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if os.name != 'nt' or attempt == 5:
                raise
            time.sleep(0.1 * (attempt + 1))


class BatchLock:
    def __init__(self, root):
        self.path = root / 'runner.lock'

    def __enter__(self):
        self.file = self.path.open('a+b')
        try:
            if not self.file.tell():
                self.file.write(b'0')
                self.file.flush()
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise ValueError('此批次已有协调程序运行') from None
        return self

    def __exit__(self, *_):
        self.file.close()


def process_alive(pid):
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False if ctypes.get_last_error() == 87 else None
        try:
            code = ctypes.c_ulong()
            return code.value == 259 if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) else None
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return None


class CliError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


# Older local runner fixtures import this name.
CodexError = CliError


def failure(message, *, cli='Codex'):
    text = message.casefold()
    categories = (
        ('quota', '报告额度不足或限流', ('usage_limit_reached', 'insufficient_quota', 'quota_exhausted',
            'quota exceeded', 'usage limit', 'rate limit', 'rate_limit_error', 'api error: 429', 'http 429',
            'status 429', 'insufficient credits')),
        ('model', '配置的模型不可用', ('model_not_found', 'model_not_in_accessible_catalog',
            'model is not supported', 'model not found')),
        ('auth', '认证失败，请检查本机 CLI 的认证配置', ('authentication', 'unauthorized',
            'not logged in', 'invalid api key', 'api error: 401', 'api error: 403', 'please run /login')),
        ('permissions', '权限不足，请检查 CLI 的工具权限', ('blocked by policy', 'permission denied', 'sandbox denied')),
        ('configuration', '启动配置不受支持', ('unknown argument', 'unexpected argument', 'unknown option', 'cannot be used with')),
    )
    for kind, label, markers in categories:
        if any(marker in text for marker in markers):
            return CliError(kind, f'{cli} {label}')
    return CliError('transient', f'{cli} 未完成本轮，请在会话目录查看本机日志')


def read_stderr(folder):
    with (folder / 'stderr.txt').open('rb') as stderr:
        stderr.seek(max(0, stderr.seek(0, os.SEEK_END) - 3000))
        return stderr.read().decode('utf-8', errors='replace')


def check_command(command, help_args, required_flags, label):
    options = dict(capture_output=True, encoding='utf-8', errors='replace', timeout=30)
    try:
        version = subprocess.run([*command, '--version'], **options)
        help_page = subprocess.run([*command, *help_args], **options)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f'等待 {label} 返回版本或帮助信息超时') from exc
    if version.returncode or help_page.returncode or any(flag not in help_page.stdout for flag in required_flags):
        raise ValueError(f'{label} 缺少所需的后台执行功能，请检查 CLI 版本')
    return {'cli': version.stdout.strip()}


@asynccontextmanager
async def cli_process(args, *, cwd, folder, prompt, on_event, timeout, env=None):
    if on_event:
        on_event({'starting': True})
    with (folder / 'stderr.txt').open('wb') as stderr:
        process = await asyncio.create_subprocess_exec(
            *args, cwd=cwd, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=stderr, start_new_session=os.name != 'nt', limit=8 * 1024 * 1024)
        try:
            if on_event:
                on_event({'pid': process.pid, 'starting': False})
            async with asyncio.timeout(timeout):
                try:
                    process.stdin.write(prompt.encode('utf-8'))
                    await process.stdin.drain()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    process.stdin.close()
                yield process
                await process.wait()
        finally:
            if process.returncode is None:
                try:
                    if os.name == 'nt':
                        kill = await asyncio.create_subprocess_exec(
                            'taskkill', '/PID', str(process.pid), '/T', '/F',
                            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                        await kill.wait()
                    else:
                        os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    pass
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                await process.wait()


async def cli_events(stdout):
    while line := await stdout.readline():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def find_codex(explicit=None):
    if explicit:
        binary = Path(explicit).resolve()
        if not binary.is_file() or binary.suffix.lower() in ('.cmd', '.bat', '.ps1'):
            raise ValueError('--codex 需要 Codex 可执行文件的路径')
        return str(binary)
    found = shutil.which('codex')
    if os.name == 'nt':
        local = Path.cwd() / 'cli-runtime' / 'node_modules' / '@openai'
        binaries = sorted(local.glob('codex-win32-*/vendor/*/bin/codex.exe'))
        if len(binaries) == 1:
            return str(binaries[0].resolve())
    if found and Path(found).suffix.lower() not in ('.cmd', '.bat', '.ps1'):
        return found
    if os.name == 'nt' and found:
        base = Path(found).parent / 'node_modules' / '@openai'
        for directory in (base, base / 'codex/node_modules/@openai'):
            binaries = sorted(directory.glob('codex-win32-*/vendor/*/bin/codex.exe'))
            if len(binaries) == 1:
                return str(binaries[0].resolve())
    raise ValueError('找不到 Codex CLI。请安装 Codex，或用 --codex 指定可执行文件')


class Codex:
    def __init__(self, binary=None):
        self.binary = find_codex(binary)

    def check(self, *, research=True):
        flags = ['--json', '--output-schema']
        if research:
            flags.append('--approve-for-me')
        return check_command([self.binary], ['exec', '--help'], flags, 'Codex')

    async def invoke(self, folder, prompt, *, schema=None, work=None, outputs=(), resume=None, timeout=240, on_event=None):
        if resume and not re.fullmatch(r'[0-9a-fA-F-]{36}', resume):
            raise CliError('protocol', '无法识别保存的 Codex 会话 ID')
        folder.mkdir(parents=True)
        cwd = work or folder
        args = [self.binary, 'exec', '--json', '--skip-git-repo-check', '-C', str(cwd), '-o', str(folder / 'reply.txt')]
        args += ['--approve-for-me', '-c', 'web_search="live"'] if work else ['--sandbox', 'read-only']
        if schema:
            save_json(folder / 'schema.json', schema)
            args += ['--output-schema', str(folder / 'schema.json')]
        args += ['resume', resume, '-'] if resume else ['-']
        session, done, error = None, False, ''
        with (folder / 'events.jsonl').open('w', encoding='utf-8') as log:
            async with cli_process(args, cwd=cwd, folder=folder, prompt=prompt, on_event=on_event, timeout=timeout) as proc:
                async for event in cli_events(proc.stdout):
                    kind = event.get('type')
                    if kind in ('thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'error'):
                        log.write(json.dumps(event, ensure_ascii=False) + '\n')
                        log.flush()
                    if kind == 'thread.started':
                        session = event.get('thread_id')
                        if resume and session != resume:
                            raise CliError('protocol', 'Codex 返回的会话与请求恢复的会话不一致')
                        if on_event and session:
                            on_event({'session': session})
                    elif kind == 'turn.completed':
                        done = True
                    elif kind in ('error', 'turn.failed'):
                        error = json.dumps(event, ensure_ascii=False)
        if proc.returncode or error or not done or not session:
            raise failure(read_stderr(folder) + '\n' + error)
        reply = (folder / 'reply.txt').read_text(encoding='utf-8')
        return session, reply
