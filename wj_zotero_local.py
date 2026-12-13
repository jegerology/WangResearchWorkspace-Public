"""Read-only Zotero Local API v3 client for the personal library.
Host must authorize object scope, preserve instance identity, and treat data as inert.
No writes, external requests, attachment paths, or automatic imports.
"""
import http.client
import json
import re
from urllib.parse import urlencode

LIMIT = 2 * 1024 * 1024
KEY = re.compile(r'[A-Z0-9]{8}')


def key(value):
    if not isinstance(value,str) or not KEY.fullmatch(value):
        raise ValueError('invalid Zotero key')
    return value


def _get(path):
    conn = http.client.HTTPConnection('127.0.0.1', 23119, timeout=5)
    try:
        conn.request('GET',path,headers={'User-Agent':'WJ-zotero-readonly/1',
                     'Zotero-API-Version':'3','Accept':'application/json',
                     'Accept-Encoding':'identity','Connection':'close'})
        with conn.getresponse() as response:
            if response.status==403:
                raise PermissionError('enable Zotero local API in Advanced settings')
            if response.status!=200 or response.getheader('Content-Encoding','identity')!='identity':
                raise ValueError('Zotero local API unavailable; redirects refused')
            raw=response.read(LIMIT+1)
            headers={k.lower():v for k,v in response.getheaders()}
        if len(raw)>LIMIT:
            raise ValueError('Zotero response exceeds limit')
        return headers,raw
    finally:
        conn.close()


class LocalZotero:
    def __init__(self, *, confirmed, transport=_get):
        if confirmed is not True:
            raise PermissionError('explicit local read authorization required')
        self.get=transport
        headers,_=self.get('/api/')
        if headers.get('zotero-api-version')!='3':
            raise ValueError('unsupported Zotero API version')
        self.server_id=headers.get('zotero-server-id')

    def _page(self,path, *, start, limit):
        if type(start) is not int or not 0<=start<=100000 or type(limit) is not int or not 1<=limit<=100:
            raise ValueError('invalid page bounds')
        headers,raw=self.get(path+'?'+urlencode({'start':start,'limit':limit,'format':'json'}))
        if headers.get('zotero-api-version')!='3' or headers.get('zotero-server-id')!=self.server_id:
            raise ValueError('Zotero instance or API changed')
        if type(raw) is not bytes or len(raw)>LIMIT:
            raise ValueError('invalid response size')
        rows=json.loads(raw)
        if type(rows) is not list or len(rows)>limit:
            raise ValueError('invalid paginated response')
        result=[]; seen=set()
        for row in rows:
            if type(row) is not dict or type(row.get('data')) is not dict:
                raise ValueError('invalid Zotero response row')
            data=row['data']; k=key(row.get('key'))
            if data.get('key')!=k or k in seen:
                raise ValueError('mismatched or duplicate object identity')
            seen.add(k)
            fields=('name','parentCollection','itemType','title','creators','date','publicationTitle',
                    'DOI','ISSN','volume','issue','pages','parentItem','contentType','filename','linkMode')
            selected={}
            for f in fields:
                if f not in data:
                    continue
                value=data[f]
                if f=='creators':
                    if type(value) is not list or len(value)>1000 or any(type(x) is not dict for x in value):
                        raise ValueError('invalid Zotero creators')
                    creator_fields=('creatorType','name','firstName','lastName')
                    value=[{name:x[name] for name in creator_fields if name in x} for x in value]
                    if any(type(v) is not str for x in value for v in x.values()):
                        raise ValueError('invalid Zotero creator field')
                elif type(value) is not str and not (f=='parentCollection' and value is False):
                    raise ValueError('invalid Zotero metadata field')
                selected[f]=value
            result.append({'key':k,'data':selected})
        return {'server_id':self.server_id,'library':'personal','items':result,
                'next_start':start+len(result) if len(result)==limit else None,
                'saved':False,'snapshot_consistency':'not guaranteed across pages'}

    def collections(self, *, start=0, limit=50):
        return self._page('/api/users/0/collections',start=start,limit=limit)

    def items(self, *, collection, start=0, limit=50):
        return self._page('/api/users/0/collections/'+key(collection)+'/items/top',start=start,limit=limit)

    def children(self, *, item, start=0, limit=50):
        return self._page('/api/users/0/items/'+key(item)+'/children',start=start,limit=limit)
