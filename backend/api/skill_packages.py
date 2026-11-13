"""Filesystem operations for the authenticated System skill library."""
from __future__ import annotations

import asyncio
import hashlib
import io
import os
import re
import shutil
import stat
import tempfile
import zipfile
import zlib
from pathlib import Path, PureWindowsPath

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from dream import skillkit
from dream.registry import Input, KEY

router = APIRouter()
_mutations = asyncio.Lock()
_hidden = {'node_modules', '__pycache__', '.git', '.venv', '__macosx'}
_max_text = 200_000
_max_archive = 10 * 1024 * 1024
_max_unpacked = 30 * 1024 * 1024
_max_entries = 1000


class SkillMetadata(Input):
    mcps: list[str] = Field(default_factory=list, max_length=100)


class SkillInput(SkillMetadata):
    name: str = Field(pattern=KEY)
    description: str = Field(min_length=1, max_length=500)
    license: str = Field(default='', max_length=200)
    compatibility: str = Field(default='', max_length=500)
    instructions: str = Field(default='', max_length=100_000)


class SkillPath(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str = Field(min_length=1, max_length=512)


class SkillWrite(SkillPath):
    content: str = Field(max_length=_max_text)
    revision: str = Field(pattern=r'^[0-9a-f]{64}$')


class SkillVisibility(Input):
    agent_key: str = Field(pattern=KEY)
    visible: StrictBool


def _root():
    from dream.config import CONFIG
    return Path(CONFIG.skills_dir).resolve()


def _invalidate():
    from dream.config import CONFIG
    skillkit._cache.pop(CONFIG.skills_dir, None)


def _registry():
    from dream.config import CONFIG
    return skillkit.get_registry(CONFIG.skills_dir)


def _installed(name: str):
    for skill in _registry():
        if skill.name == name:
            path = Path(skill.directory)
            if path.parent == _root() and not _is_link(path) and path.is_dir():
                return skill, path
    raise HTTPException(404, 'Installed skill not found')


def _is_link(path: Path):
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _visible_name(name: str):
    return not name.startswith('.') and name.casefold() not in _hidden


def _parts(path: str):
    parts = path.split('/')
    if len(path) > 512 or len(parts) > 32 or any(
        not name or not _visible_name(name) or name.endswith((' ', '.'))
        or PureWindowsPath(name).is_reserved() or re.search(r'[\\:*?"<>|\x00-\x1f]', name)
        for name in parts
    ):
        raise HTTPException(400, 'Choose a valid path inside this skill')
    return parts


def _entry(root: Path, path: str):
    target = root
    for part in _parts(path):
        target = target / part
        if _is_link(target):
            raise HTTPException(400, 'Linked files and folders cannot be managed here')
    if root not in target.resolve().parents:
        raise HTTPException(400, 'Choose a path inside this skill')
    return target


def _entries(root: Path):
    entries = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        dirs[:] = sorted(d for d in dirs if _visible_name(d) and not _is_link(parent / d))
        for name in dirs + sorted(files):
            target = parent / name
            if not _visible_name(name) or _is_link(target):
                continue
            path = target.relative_to(root).as_posix()
            if target.is_dir():
                entries.append({'path': path, 'size': 0, 'kind': 'directory'})
            elif target.is_file():
                entries.append({'path': path, 'size': target.stat().st_size, 'kind': 'file'})
            if len(entries) >= _max_entries:
                return entries
    return entries


def _read_text(file: Path):
    if not file.is_file():
        raise HTTPException(404, 'Skill file not found')
    with file.open('rb') as stream:
        data = stream.read(_max_text + 1)
    if len(data) > _max_text:
        raise HTTPException(413, 'This file exceeds the 200 KB editor limit')
    try:
        content = data.decode('utf-8')
        if '\x00' in content:
            raise UnicodeError()
    except UnicodeError:
        raise HTTPException(415, 'Only UTF-8 text files can be opened') from None
    return content, hashlib.sha256(data).hexdigest()


def _validate_manifest(content: str, name: str, directory: Path):
    meta, _ = skillkit.parse_skill_markdown(content.removeprefix('\ufeff'))
    if (meta.get('name') or directory.name) != name:
        raise HTTPException(400, 'The name in SKILL.md must match the installed skill')


def _write_text(file: Path, content: str):
    if '\x00' in content:
        raise HTTPException(415, 'Only UTF-8 text files can be saved')
    data = content.encode('utf-8')
    if len(data) > _max_text:
        raise HTTPException(413, 'This file exceeds the 200 KB editor limit')
    with tempfile.TemporaryDirectory(prefix='.write-', dir=file.parent) as temp:
        staged = Path(temp) / 'file'
        staged.write_bytes(data)
        staged.chmod(file.stat().st_mode)
        staged.replace(file)


def _package_path(root: Path, name: str):
    if not re.fullmatch(KEY, name):
        raise HTTPException(400, 'Skill name must start with a lowercase letter and contain only letters, digits, hyphens or underscores')
    return _entry(root, name)


def _mcp_names(mcps: list[str]):
    names = list(dict.fromkeys(name.strip() for name in mcps if name.strip()))
    if any(len(name) > 200 or '\n' in name or '\r' in name for name in names):
        raise HTTPException(400, 'Invalid MCP server name')
    return names


@router.get('/skills')
async def skills():
    return [{'name': s.name, 'description': s.description} for s in _registry()]


@router.post('/skills', status_code=201)
async def create_skill(data: SkillInput):
    async with _mutations:
        root = _root()
        directory = _package_path(root, data.name)
        if directory.exists() or any(s.name == data.name for s in _registry()):
            raise HTTPException(409, 'A skill with this name already exists')
        root.mkdir(parents=True, exist_ok=True)
        meta = {'name': data.name, 'description': data.description}
        if data.license:
            meta['license'] = data.license
        if data.compatibility:
            meta['compatibility'] = data.compatibility
        if data.mcps:
            meta['mcps'] = _mcp_names(data.mcps)
        body = data.instructions or '## Instructions\n'
        content = skillkit.skill_markdown(meta, f'\n{body.rstrip()}\n').encode('utf-8')
        if len(content) > _max_text:
            raise HTTPException(413, 'SKILL.md exceeds the 200 KB editor limit')
        with tempfile.TemporaryDirectory(prefix='.skill-', dir=root) as temp:
            staged = Path(temp) / 'package'
            staged.mkdir()
            (staged / 'SKILL.md').write_bytes(content)
            staged.rename(directory)
        _invalidate()
        return {'name': data.name, 'description': data.description}


def _unpack(archive: zipfile.ZipFile, package: Path, filename: str):
    entries = archive.infolist()
    if len(entries) > _max_entries:
        raise HTTPException(413, 'Archive contains more than 1,000 entries')
    entries = [entry for entry in entries
               if not any(part in {'__MACOSX', '.DS_Store', 'Thumbs.db'}
                          for part in entry.filename.split('/'))]
    manifests = [entry.filename for entry in entries if not entry.is_dir()
                 and entry.filename.split('/')[-1] == 'SKILL.md'
                 and entry.filename.count('/') <= 1]
    if 'SKILL.md' in manifests:
        manifest = 'SKILL.md'
    elif len(manifests) == 1:
        manifest = manifests[0]
    else:
        raise HTTPException(400, 'Archive must contain one SKILL.md at the root or in a top-level folder')
    prefix = manifest.removesuffix('SKILL.md')
    if prefix:
        _parts(prefix[:-1])
    seen = set()
    size = count = 0
    for entry in entries:
        path = entry.filename.rstrip('/')
        _parts(path)
        mode = stat.S_IFMT(entry.external_attr >> 16)
        if mode not in {0, stat.S_IFREG, stat.S_IFDIR} or entry.flag_bits & 1:
            raise HTTPException(400, 'Archives cannot contain links, special files or encrypted entries')
        if not entry.filename.startswith(prefix) or entry.filename == prefix:
            continue
        path = entry.filename[len(prefix):].rstrip('/')
        if path.casefold() in seen:
            raise HTTPException(400, 'Archive contains duplicate paths')
        seen.add(path.casefold())
        target = _entry(package, path)
        if entry.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if size + entry.file_size > _max_unpacked:
            raise HTTPException(413, 'Unpacked archive exceeds 30 MiB')
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(entry) as stream:
            content = stream.read(_max_unpacked - size + 1)
        size += len(content)
        if size > _max_unpacked:
            raise HTTPException(413, 'Unpacked archive exceeds 30 MiB')
        target.write_bytes(content)
        count += 1
    content, _ = _read_text(package / 'SKILL.md')
    meta, _ = skillkit.parse_skill_markdown(content.removeprefix('\ufeff'))
    name = meta.get('name') or prefix.rstrip('/') or filename
    if not isinstance(name, str):
        raise HTTPException(400, 'Invalid name in SKILL.md')
    return name, count


@router.post('/skills/upload', status_code=201)
async def upload_skill(request: Request, overwrite: bool = False,
                       filename: str = ''):
    if request.headers.get('content-type', '').split(';')[0] != 'application/zip':
        raise HTTPException(415, 'Choose a .zip archive')
    buffer = io.BytesIO()
    async for chunk in request.stream():
        if buffer.tell() + len(chunk) > _max_archive:
            raise HTTPException(413, 'Archive exceeds 10 MiB')
        buffer.write(chunk)
    async with _mutations:
        root = _root()
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.skill-', dir=root) as temp:
            staged = Path(temp) / 'package'
            staged.mkdir()
            try:
                with zipfile.ZipFile(buffer) as archive:
                    name, count = _unpack(archive, staged, filename)
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError,
                    FileExistsError, NotADirectoryError, IsADirectoryError, zlib.error):
                raise HTTPException(400, 'Invalid or unsupported skill archive') from None
            destination = _package_path(root, name)
            installed = next((s for s in _registry() if s.name == name), None)
            backup = Path(temp) / 'previous'
            if installed:
                if not overwrite:
                    raise HTTPException(409, f'Skill "{name}" is already installed')
                _, destination = _installed(name)
            if destination.exists():
                if not installed:
                    raise HTTPException(400, 'A different package occupies this folder')
                destination.rename(backup)
            try:
                # Preserve the identity even when the archive used the folder as its name.
                _validate_manifest(_read_text(staged / 'SKILL.md')[0], name, destination)
                staged.rename(destination)
            except BaseException:
                if backup.exists():
                    backup.rename(destination)
                raise
        _invalidate()
        return {'name': name, 'files': count}


@router.get('/skills/{name}')
async def skill_detail(name: str):
    skill, root = _installed(name)
    return {'name': skill.name, 'description': skill.description, 'license': skill.license,
            'compatibility': skill.compatibility, 'mcps': skill.mcps, 'files': _entries(root)}


@router.get('/skills/{name}/usage')
async def skill_usage(name: str, request: Request):
    _installed(name)
    async with request.app.state.pool.acquire() as con:
        rows = await con.fetch(
            'SELECT skill_name, agent_key, exploration_id, created_at FROM skill_usage '
            'WHERE skill_name=$1 ORDER BY created_at DESC, id DESC LIMIT 20', name)
    return {'calls': [dict(row) for row in rows]}


@router.get('/skills/{name}/file')
async def skill_file(name: str, path: str = 'SKILL.md'):
    _, root = _installed(name)
    content, revision = _read_text(_entry(root, path))
    return {'path': path, 'content': content, 'revision': revision}


@router.post('/skills/{name}/file', status_code=201)
@router.post('/skills/{name}/directory', status_code=201)
async def create_entry(name: str, data: SkillPath, request: Request):
    async with _mutations:
        _, root = _installed(name)
        target = _entry(root, data.path)
        if not target.parent.is_dir():
            raise HTTPException(404, 'Parent folder not found')
        try:
            if request.url.path.endswith('/directory'):
                target.mkdir()
            else:
                target.touch(exist_ok=False)
        except FileExistsError:
            raise HTTPException(409, 'A file or folder already exists at this path') from None
        return {'path': data.path}


@router.put('/skills/{name}/file')
async def write_skill_file(name: str, data: SkillWrite):
    async with _mutations:
        _, root = _installed(name)
        target = _entry(root, data.path)
        _, revision = _read_text(target)
        if revision != data.revision:
            raise HTTPException(409, 'This file changed after you opened it. Reopen it before saving.')
        if target == root / 'SKILL.md':
            _validate_manifest(data.content, name, root)
        _write_text(target, data.content)
        _invalidate()
        return {'revision': hashlib.sha256(data.content.encode('utf-8')).hexdigest()}


@router.put('/skills/{name}/meta')
async def update_skill_metadata(name: str, data: SkillMetadata):
    async with _mutations:
        _, root = _installed(name)
        manifest = _entry(root, 'SKILL.md')
        content, _ = _read_text(manifest)
        meta, body = skillkit.parse_skill_markdown(content.removeprefix('\ufeff'))
        if data.mcps:
            meta['mcps'] = _mcp_names(data.mcps)
        else:
            meta.pop('mcps', None)
        _write_text(manifest, skillkit.skill_markdown(meta, body))
        _invalidate()
        return {'saved': True}


@router.put('/skills/{name}/visibility')
async def skill_visibility(name: str, data: SkillVisibility, request: Request):
    async with _mutations:
        _installed(name)
        async with request.app.state.pool.acquire() as con:
            async with con.transaction():
                role = await con.fetchval(
                    'SELECT role FROM registry_agents WHERE key=$1 FOR UPDATE', data.agent_key)
                if not role:
                    raise HTTPException(404, 'Agent not found')
                if data.visible:
                    allowed = await con.fetchval(
                        "SELECT EXISTS(SELECT 1 FROM registry_tools WHERE name='skill' "
                        'AND enabled AND $1=ANY(roles))', role)
                    if not allowed or role in ('goals', 'reporter', 'mainagent'):
                        raise HTTPException(409, 'The skill tool is unavailable to this agent role')
                    await con.execute(
                        "INSERT INTO registry_agent_tools VALUES($1,'skill') ON CONFLICT DO NOTHING",
                        data.agent_key)
                    await con.execute(
                        'INSERT INTO registry_agent_skills VALUES($1,$2) ON CONFLICT DO NOTHING',
                        data.agent_key, name)
                else:
                    await con.execute(
                        'DELETE FROM registry_agent_skills WHERE agent_key=$1 AND skill_name=$2',
                        data.agent_key, name)
        return {'saved': True}


@router.delete('/skills/{name}/file')
async def delete_skill_entry(name: str, path: str):
    async with _mutations:
        _, root = _installed(name)
        target = _entry(root, path)
        if target == root / 'SKILL.md':
            raise HTTPException(400, 'SKILL.md is required. Delete the entire skill to remove it.')
        if target.is_dir():
            shutil.rmtree(target)
        elif target.is_file():
            target.unlink()
        else:
            raise HTTPException(404, 'Skill file or folder not found')
        return {'deleted': True}


@router.delete('/skills/{name}')
async def delete_skill(name: str, request: Request):
    async with _mutations:
        _, root = _installed(name)
        with tempfile.TemporaryDirectory(prefix='.skill-', dir=root.parent) as temp:
            backup = Path(temp) / 'package'
            root.rename(backup)
            _invalidate()
            try:
                async with request.app.state.pool.acquire() as con:
                    await con.execute('DELETE FROM registry_agent_skills WHERE skill_name=$1', name)
            except BaseException:
                backup.rename(root)
                _invalidate()
                raise
        return {'deleted': True}
