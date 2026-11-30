"""Local Codex process adapter for the batch coordinator."""

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
import uuid


MODEL = 'gpt-6.2-sol'
EFFORT = 'high'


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


class CodexError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def failure(message):
    text = message.casefold()
    if any(key in text for key in ('usage_limit_reached', 'insufficient_quota', 'quota_exhausted', 'usage limit has been reached', 'hit your usage limit')):
        kind = 'quota'
    elif any(key in text for key in ('model_not_found', 'model_not_in_accessible_catalog', 'model is not supported')):
        kind = 'model'
    elif any(key in text for key in ('authentication', 'unauthorized', 'not logged in', '401 unauthorized')):
        kind = 'auth'
    elif any(key in text for key in ('blocked by policy', 'permission denied', 'sandbox denied')):
        kind = 'permissions'
    elif any(key in text for key in ('unknown argument', 'unexpected argument', 'cannot be used with')):
        kind = 'configuration'
    else:
        kind = 'transient'
    return CodexError(kind, message[-1800:])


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
        # The approved route uses the login already held by the local Codex CLI.
        self.env = dict(os.environ)
        for key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL'):
            self.env.pop(key, None)

    def check(self):
        def run(*args):
            return subprocess.run([self.binary, *args], env=self.env, capture_output=True, encoding='utf-8', errors='replace', timeout=30)
        version = run('--version')
        login = run('login', 'status')
        help_page = run('exec', '--help')
        if version.returncode or help_page.returncode or '--approve-for-me' not in help_page.stdout:
            raise ValueError('此 Codex CLI 缺少自动审批能力。Windows 实测版本为 0.172.0')
        if login.returncode or 'logged in using chatgpt' not in (login.stdout + login.stderr).casefold():
            raise ValueError('请先在本机使用 ChatGPT 账户登录 Codex CLI')
        return {'cli': version.stdout.strip(), 'model': MODEL, 'effort': EFFORT, 'login': 'ChatGPT'}

    async def invoke(self, folder, prompt, *, schema=None, work=None, resume=None, timeout=240, on_event=None):
        if resume and not re.fullmatch(r'[0-9a-fA-F-]{36}', resume):
            raise CodexError('protocol', '无法识别保存的 Codex 会话 ID')
        folder.mkdir(parents=True)
        cwd = work or folder
        args = [self.binary, 'exec', '--ignore-user-config', '--strict-config',
                '-m', MODEL, '-c', f'model_reasoning_effort="{EFFORT}"', '-c', 'model_provider="openai"',
                '--json', '--skip-git-repo-check', '-C', str(cwd), '-o', str(folder / 'reply.txt')]
        args += ['--approve-for-me', '-c', 'web_search="live"'] if work else ['--sandbox', 'read-only']
        if schema:
            save_json(folder / 'schema.json', schema)
            args += ['--output-schema', str(folder / 'schema.json')]
        args += ['resume', resume, '-'] if resume else ['-']
        if on_event:
            on_event({'starting': True})
        with (folder / 'stderr.txt').open('wb') as stderr, (folder / 'events.jsonl').open('wb') as log:
            proc = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=self.env, stdin=asyncio.subprocess.PIPE,
                         stdout=asyncio.subprocess.PIPE, stderr=stderr, start_new_session=os.name != 'nt', limit=4 * 1024 * 1024)
            session, done, error = None, False, ''
            try:
                if on_event:
                    on_event({'pid': proc.pid, 'starting': False})
                proc.stdin.write(prompt.encode('utf-8'))
                try:
                    await proc.stdin.drain()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                proc.stdin.close()
                async with asyncio.timeout(timeout):
                    while line := await proc.stdout.readline():
                        try:
                            event = json.loads(line)
                            kind = event.get('type')
                        except (ValueError, AttributeError):
                            continue
                        if kind in ('thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'error'):
                            log.write(line)
                            log.flush()
                        if kind == 'thread.started':
                            session = event.get('thread_id')
                            if resume and session != resume:
                                raise CodexError('protocol', 'Codex 返回的会话与请求恢复的会话不一致')
                            if on_event and session:
                                on_event({'session': session})
                        elif kind == 'turn.completed':
                            done = True
                        elif kind in ('error', 'turn.failed'):
                            error = json.dumps(event, ensure_ascii=False)
                    await proc.wait()
            except BaseException:
                if proc.returncode is None:
                    if os.name == 'nt':
                        kill = await asyncio.create_subprocess_exec('taskkill', '/PID', str(proc.pid), '/T', '/F',
                                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                        await kill.wait()
                    else:
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    if proc.returncode is None:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass
                    await proc.wait()
                raise
        if proc.returncode or error or not done or not session:
            with (folder / 'stderr.txt').open('rb') as stderr:
                stderr.seek(max(0, stderr.seek(0, os.SEEK_END) - 3000))
                details = stderr.read().decode('utf-8', errors='replace')
            raise failure(details + '\n' + error + f'\nCodex exit {proc.returncode}')
        reply = (folder / 'reply.txt').read_text(encoding='utf-8')
        return session, reply
