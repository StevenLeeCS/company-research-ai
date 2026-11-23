"""Publish a complete set of files with input protection and rollback."""

import os
from pathlib import Path
import shutil
import tempfile

from .errors import TaskError


def same_file(left, right):
    if left.resolve() == right.resolve():
        return True
    return left.exists() and right.exists() and os.path.samefile(left,right)


def publish_files(directory, contents, protected, replace=False, *, nested=False):
    directory=Path(directory).resolve()
    protected=[Path(p).resolve() for p in protected]
    targets={}
    try:
        for name,content in contents.items():
            if (not name or '\\' in name or Path(name).drive or Path(name).is_absolute()
                    or any(part in ('', '.', '..') for part in name.split('/'))
                    or (not nested and '/' in name)):
                raise TaskError('invalid_output_name',name,'输出文件名不能包含路径。')
            if not isinstance(content,str):
                raise TaskError('invalid_output_content',name,'输出内容必须为文本。')
            target=directory/name
            if not target.resolve().is_relative_to(directory):
                raise TaskError('invalid_output_path',target,'输出位置超出指定目录。')
            if any(same_file(target,p) for p in protected):
                raise TaskError('protected_input',target,'输出会覆盖输入文件或其别名，已拒绝。')
            if target.exists() and not target.is_file():
                raise TaskError('invalid_output_path',target,'输出位置不是普通文件。')
            if target.exists() and not replace:
                raise TaskError('output_exists',target,'结果已存在；请使用新目录或重新准备批次。')
            if any(same_file(target,other) for other in targets.values()):
                raise TaskError('aliased_outputs',target,'输出文件不能互为别名。')
            targets[name]=target
        directory.mkdir(parents=True,exist_ok=True)
        # Keep failed recovery backups outside an auto-cleaning context manager.
        stage=Path(tempfile.mkdtemp(prefix='.publish-',dir=directory)).resolve()
        keep_stage=False
        try:
            new,old=stage/'new',stage/'old'
            new.mkdir(); old.mkdir()
            for name,content in contents.items():
                (new/name).parent.mkdir(parents=True,exist_ok=True)
                with (new/name).open('w',encoding='utf-8',newline='\n') as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
            saved=[]
            published=[]
            try:
                for name,target in targets.items():
                    if not target.resolve().is_relative_to(directory):
                        raise TaskError('invalid_output_path',target,'输出位置超出指定目录。')
                    # Recheck after staging; replace never relaxes input protection.
                    if any(same_file(target,p) for p in protected):
                        raise TaskError('protected_input',target,'输出位置在暂存期间变成了输入别名。')
                    if target.exists():
                        if not replace:
                            raise TaskError('output_exists',target,'结果在暂存期间已出现。')
                        (old/name).parent.mkdir(parents=True,exist_ok=True)
                        os.replace(target,old/name)
                        saved.append(name)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    os.replace(new/name,target)
                    published.append(name)
            except (OSError,TaskError) as original:
                recovery_errors=[]
                for name in reversed(published):
                    try:
                        targets[name].unlink(missing_ok=True)
                    except OSError as exc:
                        recovery_errors.append(str(targets[name])+': '+str(exc))
                for name in reversed(saved):
                    try:
                        os.replace(old/name,targets[name])
                    except OSError as exc:
                        recovery_errors.append(str(old/name)+': '+str(exc))
                if recovery_errors:
                    keep_stage=True
                    raise TaskError('rollback_failed',stage,
                                    '发布失败且恢复未全部成功；保留此目录的 old 备份，请人工恢复：'+
                                    '；'.join(recovery_errors),3) from original
                raise
        finally:
            # Verify the exact owned target before any recursive cleanup.
            if not keep_stage and stage.parent==directory and stage.name.startswith('.publish-'):
                shutil.rmtree(stage)
        return {name:str(target) for name,target in targets.items()}
    except OSError as exc:
        raise TaskError('write_failed',directory,'文件发布失败，已尝试恢复原有结果。',3) from exc
