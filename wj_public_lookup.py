"""Read-only DOI lookup. Model proposals never become arbitrary HTTP requests."""
import hashlib
import http.client
import json
import re
from urllib.parse import quote
from datetime import datetime, timezone

DOI = re.compile(r'10\.[0-9]{4,9}/[^\s\x00-\x1f\x7f]{1,250}', re.ASCII)
LIMIT = 512 * 1024


def normalize(value):
    if not isinstance(value, str) or not DOI.fullmatch(value) or not value.isascii():
        raise ValueError('invalid DOI')
    return value.lower()


def fetch_crossref(doi):
    doi = normalize(doi)
    conn = http.client.HTTPSConnection('api.crossref.org', timeout=8)
    try:
        conn.request('GET', '/works/' + quote(doi, safe=''), headers={
            'Accept': 'application/json', 'Accept-Encoding': 'identity',
            'User-Agent': 'WJ-research-metadata/1', 'Connection': 'close'})
        with conn.getresponse() as response:
            if response.status != 200 or response.getheader('Content-Encoding', 'identity') != 'identity':
                raise ValueError('Crossref unavailable; no redirect or fallback')
            if response.getheader('Content-Type', '').split(';')[0].strip().lower() != 'application/json':
                raise ValueError('unexpected content type')
            data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError('response too large')
        return data
    finally:
        conn.close()


def lookup(proposal, *, approved_doi, network_allowed, transport=fetch_crossref):
    """Host supplies explicitly permitted public identifier; no full text or notes."""
    if network_allowed is not True:
        raise PermissionError('network disabled')
    if type(proposal) is not dict or set(proposal) != {'tool', 'doi'} or proposal['tool'] != 'crossref_work':
        raise ValueError('unknown tool or unexpected arguments')
    doi = normalize(proposal['doi'])
    if doi != normalize(approved_doi):
        raise PermissionError('identifier outside approved scope')
    raw = transport(doi)
    if type(raw) is not bytes or len(raw) > LIMIT:
        raise ValueError('invalid response')
    doc = json.loads(raw)
    if type(doc) is not dict or doc.get('status') != 'ok' or type(doc.get('message')) is not dict:
        raise ValueError('invalid Crossref envelope')
    row = doc['message']
    if normalize(row.get('DOI')) != doi:
        raise ValueError('DOI mismatch')
    fields = ('title', 'author', 'container-title', 'ISSN', 'published', 'published-online',
              'published-print', 'volume', 'issue', 'page', 'publisher', 'type')
    return {'doi': doi, 'metadata': {k: row[k] for k in fields if k in row},
            'source': 'https://api.crossref.org/works/' + quote(doi, safe=''),
            'retrieved_at': datetime.now(timezone.utc).isoformat(),
            'response_sha256': hashlib.sha256(raw).hexdigest(),
            'journal_metrics': 'not-provided-by-this-adapter', 'saved': False}
