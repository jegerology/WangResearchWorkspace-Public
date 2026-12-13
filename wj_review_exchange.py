"""Shared review exchange contract. All remote reports are untrusted draft text."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote

MAX = 512 * 1024
REPOSITORY = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}')
BRANCH = 'review-exchange'
TOKEN = re.compile(r'[a-f0-9]{32}')
HASH = re.compile(r'[a-f0-9]{64}')
DOI = re.compile(r'10\.[0-9]{4,9}/[!-~]{1,250}')
SECTIONS = ('abstract','background','methods','figures','results','innovation','limitations','relevance')
TASK_FIELDS = {'schema','id','channel','doi','pdf_sha256','template'}


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def validate(task):
    if type(task) is not dict or set(task)!=TASK_FIELDS or task['schema']!='wj.review.task/1':
        raise ValueError('invalid task contract')
    if not isinstance(task['id'],str) or not TOKEN.fullmatch(task['id']):
        raise ValueError('invalid task identity')
    if task['channel'] not in ('work-local','github') or task['template']!='research-review-cn/1':
        raise ValueError('unknown channel or template')
    if task['doi'] is not None and (not isinstance(task['doi'],str) or not DOI.fullmatch(task['doi'])):
        raise ValueError('invalid DOI')
    if task['channel']=='github':
        if task['doi'] is None or task['pdf_sha256'] is not None:
            raise ValueError('GitHub exchange is DOI-only')
    elif not isinstance(task['pdf_sha256'],str) or not HASH.fullmatch(task['pdf_sha256']):
        raise ValueError('local task requires source digest')
    return task


def request(task):
    validate(task)
    return {'task':task,'task_sha256':digest(task),'instructions':
            'Read only the approved source. Return result.json matching wj.review.result/1. '
            'Write Chinese sections: '+', '.join(SECTIONS)+
            '. Distinguish observed evidence, interpretation, and missing data. '
            'Do not fabricate figures, numbers or pages. Do not modify request.json.'}


def report(task, raw):
    validate(task)
    if type(raw) is not bytes or len(raw)>MAX:
        raise ValueError('result exceeds budget')
    value=json.loads(raw)
    if type(value) is not dict or set(value)!={'schema','task_id','task_sha256','sections'} or value['schema']!='wj.review.result/1':
        raise ValueError('invalid result schema')
    if value['task_id']!=task['id'] or value['task_sha256']!=digest(task):
        raise ValueError('wrong task or stale request')
    sections=value['sections']
    if type(sections) is not dict or set(sections)!=set(SECTIONS):
        raise ValueError('missing or unexpected sections')
    rows=[]
    for name in SECTIONS:
        t=sections[name]
        if not isinstance(t,str) or not t.strip() or len(t)>20000 or '\0' in t:
            raise ValueError('invalid section text')
        rows.append({'heading':name,'text':t})
    return {'task_id':task['id'],'task_sha256':digest(task),
            'result_sha256':hashlib.sha256(raw).hexdigest(),'sections':rows,
            'review_required':True,'saved':False,'render_as':'plain-text-blocks',
            'evidence_verified':False}


class LocalExchange:
    """Dedicated trusted directory, not an arbitrary folder watcher."""
    def __init__(self, root):
        self.root=Path(root).resolve(strict=True)
        if not self.root.is_dir(): raise ValueError('directory required')

    def _dir(self,task):
        validate(task)
        if task['channel']!='work-local': raise ValueError('wrong channel')
        path=self.root/task['id']
        if path.is_symlink(): raise ValueError('symlink refused')
        return path

    def publish(self,task,pdf,*,confirmed):
        if confirmed is not True: raise PermissionError('explicit share consent required')
        if type(pdf) is not bytes or len(pdf)>64*1024*1024 or not pdf.startswith(b'%PDF-') or hashlib.sha256(pdf).hexdigest()!=task['pdf_sha256']:
            raise ValueError('source mismatch')
        path=self._dir(task)
        path.mkdir(exist_ok=False)
        # Request is published last, as the readiness marker. A partial directory is not a task.
        with (path/'source.pdf').open('xb') as f: f.write(pdf)
        with tempfile.NamedTemporaryFile(dir=path,delete=False) as f:
            tmp=Path(f.name); f.write(canonical(request(task)))
        try: os.replace(tmp,path/'request.json')
        finally: tmp.unlink(missing_ok=True)
        return path

    def receive(self,task):
        path=self._dir(task)/'result.json'
        if path.is_symlink(): raise ValueError('symlink refused')
        with path.open('rb') as f: raw=f.read(MAX+1)
        return report(task,raw)


class GitHubExchange:
    """Explicit per-task upload to an explicitly configured private repo/branch. No PDFs, no arbitrary path.
    Transport injected for tests. Token storage and Work trigger are host concerns.
    """
    def __init__(self, token, *, repository=None, transport=None):
        if (not isinstance(repository,str) or not REPOSITORY.fullmatch(repository)
                or repository.split('/')[1] in ('.','..')):
            raise ValueError('explicit private review repository required')
        if not isinstance(token,str) or not token or len(token)>4096 or not token.isascii() or any(ord(c)<33 or ord(c)>126 for c in token):
            raise ValueError('invalid credential')
        self._repo=repository
        self._token=token
        self._transport=transport or self._http

    def _http(self,method,path,payload):
        conn=http.client.HTTPSConnection('api.github.com',443,timeout=10)
        try:
            conn.request(method,path,body=None if payload is None else canonical(payload),headers={
                'Authorization':'Bearer '+self._token,'Accept':'application/vnd.github+json',
                'Content-Type':'application/json','Accept-Encoding':'identity','Connection':'close',
                'User-Agent':'WJ-review-exchange/1','X-GitHub-Api-Version':'2022-11-28'})
            with conn.getresponse() as response:
                if response.getheader('Content-Encoding','identity')!='identity':
                    raise ValueError('unexpected encoding')
                raw=response.read(2*MAX+1)
                if len(raw)>2*MAX: raise ValueError('response too large')
                return response.status,json.loads(raw)
        finally: conn.close()

    def _check(self):
        status,meta=self._transport('GET','/repos/'+self._repo,None)
        if status!=200 or type(meta) is not dict or meta.get('full_name')!=self._repo or meta.get('private') is not True:
            raise PermissionError('approved private repository unavailable')

    def _path(self,task,name):
        validate(task)
        if task['channel']!='github' or name not in ('request.json','result.json'):
            raise ValueError('wrong exchange channel')
        return '/repos/'+self._repo+'/contents/tasks/'+task['id']+'/'+name

    def publish(self,task,*,confirmed):
        if confirmed is not True: raise PermissionError('explicit remote share consent required')
        path=self._path(task,'request.json')
        self._check()
        status,_=self._transport('PUT',path,{'message':'WJ review task '+task['id'],
             'branch':BRANCH,'content':base64.b64encode(canonical(request(task))).decode('ascii')})
        if status!=201: raise ValueError('task not created; existing files are not overwritten')
        return {'task_id':task['id'],'published':True,'work_triggered':False}

    def receive(self,task,*,confirmed):
        if confirmed is not True: raise PermissionError('explicit connection consent required')
        path=self._path(task,'result.json')
        self._check()
        status,body=self._transport('GET',path+'?ref='+quote(BRANCH,safe=''),None)
        if status!=200 or body.get('encoding')!='base64' or body.get('path')!='tasks/'+task['id']+'/result.json':
            raise ValueError('report unavailable')
        encoded=body.get('content')
        if not isinstance(encoded,str) or len(encoded)>2*MAX: raise ValueError('invalid content size')
        return report(task,base64.b64decode(encoded.replace('\n',''),validate=True))
