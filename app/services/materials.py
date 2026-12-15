"""User-defined checklists and private, downloadable attachments for each application."""
from hashlib import sha256
import re
from typing import Annotated
import unicodedata
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Path, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app import database as store

router = APIRouter(prefix='/api/materials')
Key = Annotated[int, Path(ge=1, le=2**63 - 1)]
MAX_BYTES = 20 * 1024 * 1024
# Store documents as opaque data. No expansion, rendering or filesystem paths.
EXTENSIONS = 'pdf doc docx odt rtf xls xlsx ods ppt pptx txt csv md tex jpg jpeg png webp heic tif tiff zip 7z'.split()


def attach(db, jobs):
    """Only counts enter the workspace list. Never read file content for progress."""
    counts = {r['job_id']: r for r in db.execute("""
        SELECT i.job_id, count(DISTINCT i.id) AS total,
               count(DISTINCT CASE WHEN i.done THEN i.id END) AS done, count(f.id) AS files
        FROM material_items AS i LEFT JOIN material_files AS f ON f.item_id=i.id
        GROUP BY i.job_id""")}
    for job in jobs:
        row = counts.get(job['id'])
        job['materials_summary'] = {k: row[k] if row else 0 for k in ('total', 'done', 'files')}
    return jobs


def _job(db, job_id):
    if not db.execute('SELECT 1 FROM jobs WHERE id=?', (job_id,)).fetchone():
        raise HTTPException(404, '找不到岗位')


def _item(db, job_id, item_id):
    if not db.execute('SELECT 1 FROM material_items WHERE job_id=? AND id=?', (job_id, item_id)).fetchone():
        raise HTTPException(404, '找不到该岗位的材料')


def _clean(value, *, note=False):
    text = value.strip()
    if any(unicodedata.category(c) in ('Cc', 'Cs') and not (note and c in '\n\r\t') for c in text):
        raise ValueError('请移除不可见控制字符')
    if not note and (not text or len(text) > 160):
        raise ValueError('材料名称需为 1 至 160 字')
    return text


def _validate_names(db, job_id, names, ignore=None):
    used = {r['name'].casefold() for r in db.execute(
        'SELECT id, name FROM material_items WHERE job_id=?', (job_id,)) if r['id'] != ignore}
    for name in names:
        key = name.casefold()
        if key in used:
            raise ValueError(f'材料「{name}」已在清单中，请换个名称')
        used.add(key)


def _filename(value):
    name = unicodedata.normalize('NFKC', value or '')
    if (not name or name != name.strip() or name.startswith('.')
            or any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') for c in name)
            or len(name.encode('utf-8')) > 240 or re.search(r'[<>:"/\\|?*]', name)
            or re.match(r'(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])\s*\.', name)):
        raise ValueError('请使用不带路径的有效文件名')
    if '.' not in name or name.rsplit('.', 1)[1].lower() not in EXTENSIONS:
        raise ValueError('请选择文档、图片、ZIP 或 7Z 文件')
    return name


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class NewItems(Input):
    names: list[str] = Field(min_length=1, max_length=50)
    note: str = Field(default='', max_length=4000)


class EditItem(Input):
    name: str
    note: str = Field(max_length=4000)


class CheckItem(Input):
    done: bool


class Confirm(Input):
    confirm: bool


class RemoveItem(Confirm):
    file_ids: list[int] = Field(default_factory=list)


@router.get('/{job_id}')
def checklist(job_id: Key):
    with store.session() as db:
        _job(db, job_id)
        items = {r['id']: dict(r, done=bool(r['done']), files=[]) for r in db.execute(
            'SELECT id, name, note, done FROM material_items WHERE job_id=? ORDER BY id', (job_id,))}
        for row in db.execute("""SELECT f.id, f.item_id, f.filename, f.created_at, length(f.content) AS size
                                FROM material_files f JOIN material_items i ON i.id=f.item_id
                                WHERE i.job_id=? ORDER BY f.id DESC""", (job_id,)):
            items[row['item_id']]['files'].append(dict(row))
        return dict(items=list(items.values()), max_bytes=MAX_BYTES, extensions=EXTENSIONS)


@router.post('/{job_id}/add')
def add(job_id: Key, data: NewItems):
    names = [_clean(name) for name in data.names]
    note = _clean(data.note, note=True)
    with store.session(True) as db:
        _job(db, job_id)
        _validate_names(db, job_id, names)
        db.executemany('INSERT INTO material_items(job_id, name, note, created_at) VALUES(?,?,?,?)',
                       [(job_id, name, note, store.now()) for name in names])
    return dict(added=len(names))


@router.post('/{job_id}/{item_id}/edit')
def edit(job_id: Key, item_id: Key, data: EditItem):
    name = _clean(data.name)
    with store.session(True) as db:
        _item(db, job_id, item_id)
        _validate_names(db, job_id, [name], ignore=item_id)
        db.execute('UPDATE material_items SET name=?, note=? WHERE id=?',
                   (name, _clean(data.note, note=True), item_id))
    return dict(ok=True)


@router.post('/{job_id}/{item_id}/check')
def check(job_id: Key, item_id: Key, data: CheckItem):
    with store.session(True) as db:
        _item(db, job_id, item_id)
        db.execute('UPDATE material_items SET done=? WHERE id=?', (data.done, item_id))
    return dict(done=data.done)


@router.post('/{job_id}/{item_id}/remove')
def remove(job_id: Key, item_id: Key, data: RemoveItem):
    if not data.confirm:
        raise ValueError('请先确认删除材料')
    with store.session(True) as db:
        _item(db, job_id, item_id)
        current = [r[0] for r in db.execute('SELECT id FROM material_files WHERE item_id=? ORDER BY id', (item_id,))]
        if current != sorted(data.file_ids):
            raise HTTPException(409, '附件已变化，请刷新清单后再删除')
        db.execute('DELETE FROM material_items WHERE id=?', (item_id,))
    return dict(ok=True)


@router.post('/{job_id}/{item_id}/files')
def upload(job_id: Key, item_id: Key, file: UploadFile):
    name = _filename(file.filename)
    content = file.file.read(MAX_BYTES + 1)
    if not content:
        raise ValueError('附件不能为空')
    if len(content) > MAX_BYTES:
        raise HTTPException(413, '单个附件不能超过 20 MB')
    digest = sha256(content).hexdigest()
    with store.session(True) as db:
        _item(db, job_id, item_id)
        if db.execute('SELECT 1 FROM material_files WHERE item_id=? AND digest=?', (item_id, digest)).fetchone():
            raise ValueError('这份文件已经保存在该材料中')
        record = db.execute("""INSERT INTO material_files(item_id, filename, created_at, digest, content)
                              VALUES(?,?,?,?,?)""", (item_id, name, store.now(), digest, content))
        return dict(id=record.lastrowid)


@router.get('/{job_id}/{item_id}/files/{file_id}')
def download(job_id: Key, item_id: Key, file_id: Key):
    with store.session() as db:
        _item(db, job_id, item_id)
        row = db.execute('SELECT filename, content FROM material_files WHERE id=? AND item_id=?',
                         (file_id, item_id)).fetchone()
        if not row:
            raise HTTPException(404, '找不到此附件')
        name = quote(_filename(row['filename']), safe='')
        return Response(row['content'], media_type='application/octet-stream', headers={
            'Content-Disposition': f"attachment; filename*=UTF-8''{name}",
            'X-Content-Type-Options': 'nosniff', 'Cross-Origin-Resource-Policy': 'same-origin'
        })


@router.post('/{job_id}/{item_id}/files/{file_id}/remove')
def remove_file(job_id: Key, item_id: Key, file_id: Key, data: Confirm):
    if not data.confirm:
        raise ValueError('请先确认删除附件')
    with store.session(True) as db:
        _item(db, job_id, item_id)
        deleted = db.execute('DELETE FROM material_files WHERE id=? AND item_id=?', (file_id, item_id))
        if not deleted.rowcount:
            raise HTTPException(404, '找不到此附件')
    return dict(ok=True)
