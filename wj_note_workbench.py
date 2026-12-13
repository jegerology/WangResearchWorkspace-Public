"""Host adapter: existing note records -> readable snapshots and inert Word exports."""
import hashlib
import io
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from wj_note_files import materialize, literal, _attachment
from wj_learning_bundle import mapping as learning_mapping
from wj_learning_projection import project_images

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
ET.register_namespace('w', W)


def h(raw):
    return hashlib.sha256(raw).hexdigest()


def get_note(store, request):
    if type(request) is not dict or set(request) != {'id', 'version'} or not isinstance(request['id'], str) or type(request['version']) is not int:
        raise ValueError('invalid note selection')
    note = store.get_note(request['id'])
    if not note or note['version'] != request['version']:
        raise ValueError('note changed; reload before exporting')
    return note


def snapshot(store, request):
    from wj_core import asset_path
    with store.lock:
        note = get_note(store, request)
        ids = list(dict.fromkeys(x for x in [note.get('file_id'), *note.get('attachments', [])] if x))
        if note.get('file') and not note.get('file_id'):
            raise ValueError('relink legacy filename to an explicit attachment ID before export')
        if len(ids)>64: raise ValueError('attachment count exceeds readable copy budget')
        attachments = []; catalog={}; total=0
        bundle=learning_mapping(store,note['id'])['bundle']
        with store.connect() as c:
            for key in ids:
                row = c.execute('SELECT name,sha,size FROM files WHERE id=?', (key,)).fetchone()
                if row is None or row['size'] > 32*1024*1024:
                    raise ValueError('attachment missing or too large for readable copy')
                path = asset_path(store.dir, row['sha'], row['name'])
                if path.resolve() != path or not path.is_file() or path.stat().st_size != row['size']:
                    raise ValueError('attachment unavailable')
                total+=row['size']
                if total>64*1024*1024: raise ValueError('total attachment copy budget exceeded')
                raw = path.read_bytes()
                if h(raw) != row['sha']:
                    raise ValueError('attachment changed')
                attachments.append((row['name'],raw))
                if bundle is not None:
                    filename,_=_attachment(row['name'],raw)
                    catalog[key]=(row['sha'],row['size'],filename)
        category = note.get('category','')
        body=note['body']
        revision_data=note
        if bundle is not None:
            body=project_images(body,bundle['files'],catalog)
            # A new projection format needs a new derived revision; old exports
            # remain untouched, including any outside edits to their contents.
            revision_data={'projection':'learning-inline-v1','note':note,'bundle':bundle}
        md = '# '+literal(note['title'])+'\n\n分类：'+literal(category)+'\n\n'+body+'\n\n来源：'+literal(note.get('source',''))+'\n'
        revision = h(json.dumps(revision_data,ensure_ascii=False,sort_keys=True).encode())
        return materialize(store.dir,module='knowledge',category='cat-'+h(category.encode())[:20],
            object_id='note-'+h(note['id'].encode())[:24],revision=revision,markdown=md,
            attachments=attachments,confirmed=True)


def word_bytes(note):
    """Minimal editable OOXML; note text only, no macros, hyperlinks or embedded files."""
    def e(parent, tag, **attrs):
        return ET.SubElement(parent, '{'+W+'}'+tag, {'{'+W+'}'+k:str(v) for k,v in attrs.items()})
    doc=ET.Element('{'+W+'}document'); body=e(doc,'body')
    def para(text,heading=False):
        if any(ord(c)<32 and c not in '\t\n\r' for c in text): raise ValueError('invalid XML text')
        p=e(body,'p'); pp=e(p,'pPr'); e(pp,'spacing',line=492,lineRule='exact'); e(pp,'jc',val='left' if heading else 'both')
        if not heading: e(pp,'ind',firstLineChars=200)
        r=e(p,'r'); rp=e(r,'rPr'); e(rp,'rFonts',ascii='Times New Roman',hAnsi='Times New Roman',eastAsia='宋体'); e(rp,'sz',val=28 if heading else 24)
        if heading: e(rp,'b')
        t=e(r,'t'); t.set('{http://www.w3.org/XML/1998/namespace}space','preserve'); t.text=text
    para(note['title'],True)
    for line in note['body'].splitlines():
        if line.startswith('#') and ' ' in line and set(line.split(' ',1)[0])=={'#'}: para(line.split(' ',1)[1],True)
        else: para(line)
    if note.get('source'): para('来源：'+note['source'])
    sect=e(body,'sectPr'); e(sect,'pgSz',w=11906,h=16838); e(sect,'pgMar',top=1361,bottom=1361,left=1361,right=1361,header=720,footer=720,gutter=0)
    out=io.BytesIO()
    with ZipFile(out,'w',ZIP_DEFLATED) as z:
        def put(name, data):
            info=ZipInfo(name); info.compress_type=ZIP_DEFLATED
            z.writestr(info,data)
        put('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        put('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        put('word/document.xml',ET.tostring(doc,encoding='utf-8',xml_declaration=True))
    return out.getvalue()


def export_word(store, request):
    from wj_core import atomic_write
    with store.lock:
        note=get_note(store,request)
        raw=word_bytes(note)
        directory=store.dir/'exports'/'other'
        if directory.resolve()!=directory or not directory.is_dir(): raise ValueError('unsafe export directory')
        path=directory/('note-'+h(note['id'].encode())[:24]+'-R'+str(note['version'])+'-'+h(raw)[:16]+'.docx')
        if path.is_symlink(): raise ValueError('unsafe export file')
        if path.exists():
            if path.read_bytes()!=raw: raise ValueError('existing export edited')
        else: atomic_write(path,raw)
        return raw,path.relative_to(store.dir).as_posix()
