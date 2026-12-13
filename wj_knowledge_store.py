"""Transactional knowledge revision catalog. No network, UI, model or legacy mutation."""
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from uuid import uuid4

TOKEN = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
HEX = re.compile(r"[0-9a-f]{64}")
MAX_TEXT = 2_000_000
MAX_ASSETS = 16_000_000
FIELDS = {"title", "category", "kind", "review", "format", "attachments"}
DDL = (
    "CREATE TABLE IF NOT EXISTS kc_objects (id TEXT PRIMARY KEY, source TEXT NOT NULL, slug TEXT NOT NULL, working TEXT, accepted TEXT, seen TEXT, reviewed TEXT, generation INTEGER NOT NULL, UNIQUE(source,slug))",
    "CREATE TABLE IF NOT EXISTS kc_blobs (sha TEXT PRIMARY KEY, content BLOB NOT NULL)",
    "CREATE TABLE IF NOT EXISTS kc_revisions (id TEXT PRIMARY KEY, object_id TEXT NOT NULL REFERENCES kc_objects(id), envelope TEXT NOT NULL, body_sha TEXT NOT NULL REFERENCES kc_blobs(sha))",
    "CREATE TABLE IF NOT EXISTS kc_events (op TEXT PRIMARY KEY, object_id TEXT NOT NULL REFERENCES kc_objects(id), request TEXT NOT NULL, action TEXT NOT NULL, old_working TEXT, new_working TEXT, old_accepted TEXT, new_accepted TEXT, remote TEXT, actor TEXT NOT NULL, at TEXT NOT NULL, result TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS kc_stage_events (revision TEXT PRIMARY KEY REFERENCES kc_revisions(id), object_id TEXT NOT NULL REFERENCES kc_objects(id), previous_seen TEXT, at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS kc_annotations (id TEXT PRIMARY KEY, object_id TEXT NOT NULL REFERENCES kc_objects(id), revision TEXT NOT NULL REFERENCES kc_revisions(id), body TEXT NOT NULL)",
)


class Conflict(ValueError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def token(value):
    return isinstance(value, str) and TOKEN.fullmatch(value) is not None


def sha(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def text(value, limit=MAX_TEXT):
    if type(value) is not bytes or len(value) > limit or b"\0" in value:
        raise ValueError("invalid text bytes")
    value.decode("utf-8")
    return value


def metadata(value):
    if type(value) is not dict or set(value) != FIELDS:
        raise ValueError("invalid metadata fields")
    if not isinstance(value["title"], str) or not value["title"].strip() or len(value["title"]) > 300 or not value["title"].isprintable():
        raise ValueError("invalid title")
    if not token(value["category"]) or value["kind"] not in ("knowledge", "sop") or value["review"] not in ("pending", "verified"):
        raise ValueError("invalid category/kind/review")
    if value["format"] not in ("plain", "markdown"):
        raise ValueError("unsupported format")
    a = value["attachments"]
    if type(a) is not dict or len(a) > 64 or any(not token(k) or not sha(v) for k, v in a.items()):
        raise ValueError("invalid attachment references")
    return json.loads(canonical(value))


def remote_envelope(source, slug, version, parent, body, meta, deleted=False):
    if not token(source) or source == "local" or not token(slug):
        raise ValueError("invalid publishing identity")
    if type(version) is not int or not 1 <= version <= 2**31-1:
        raise ValueError("invalid remote version")
    if (version == 1 and parent is not None) or (version > 1 and not sha(parent)) or type(deleted) is not bool:
        raise ValueError("invalid remote parent/deletion")
    return dict(origin="remote", source=source, slug=slug, version=version,
                parent=parent, body_sha=digest(text(body)), meta=metadata(meta), deleted=deleted)


def revision_id(envelope):
    return digest(canonical(envelope).encode("ascii"))


def stamp():
    return datetime.now(timezone.utc).isoformat()


class KnowledgeStore:
    """Explicit opt-in catalog; can use a disposable or existing SQLite database.
    The caller must authenticate remote sources and enforce workspace writer policy.
    No legacy notes/SOP/ELN tables are read or changed.
    """
    def __init__(self, db):
        self.db = str(db)
        with self._tx() as c:
            for sql in DDL:
                c.execute(sql)

    @contextmanager
    def _tx(self):
        with closing(sqlite3.connect(self.db, timeout=15)) as c:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            with c:
                c.execute("BEGIN IMMEDIATE")
                yield c

    def _obj(self, c, oid):
        r = c.execute("SELECT * FROM kc_objects WHERE id=?", (oid,)).fetchone()
        if r is None:
            raise Conflict("unknown object")
        return dict(r)

    def _rev(self, c, oid, rid):
        if rid is None:
            return None
        r = c.execute("SELECT * FROM kc_revisions WHERE id=? AND object_id=?", (rid, oid)).fetchone()
        if r is None:
            raise Conflict("missing/cross-object revision")
        e = json.loads(r["envelope"])
        if revision_id(e) != rid or e["body_sha"] != r["body_sha"]:
            raise Conflict("revision integrity mismatch")
        self._blob(c, e["body_sha"])
        for h in e["meta"]["attachments"].values():
            self._blob(c, h)
        return e

    def _blob(self, c, h):
        r = c.execute("SELECT content FROM kc_blobs WHERE sha=?", (h,)).fetchone()
        if r is None or digest(r[0]) != h:
            raise Conflict("missing or damaged blob")
        return r[0]

    def _put_blob(self, c, data):
        h = digest(data)
        c.execute("INSERT OR IGNORE INTO kc_blobs VALUES(?,?)", (h, data))
        if self._blob(c, h) != data:
            raise Conflict("blob collision")
        return h

    def _insert(self, c, oid, e, body, assets):
        if type(assets) is not dict or len(assets) > 64 or any(not sha(h) or type(b) is not bytes or digest(b) != h for h, b in assets.items()):
            raise ValueError("invalid attachment payload")
        if sum(map(len, assets.values())) > MAX_ASSETS or not set(assets) <= set(e["meta"]["attachments"].values()):
            raise ValueError("attachment budget/reference mismatch")
        if self._put_blob(c, text(body)) != e["body_sha"]:
            raise ValueError("body digest mismatch")
        for b in assets.values():
            self._put_blob(c, b)
        if sum(len(self._blob(c, h)) for h in set(e["meta"]["attachments"].values())) > MAX_ASSETS:
            raise ValueError("attachment total exceeds budget")
        rid = revision_id(e)
        c.execute("INSERT OR IGNORE INTO kc_revisions VALUES(?,?,?,?)", (rid, oid, canonical(e), e["body_sha"]))
        if self._rev(c, oid, rid) != e:
            raise Conflict("revision collision")
        return rid

    def _new(self, c, source, slug):
        oid = uuid4().hex
        c.execute("INSERT INTO kc_objects VALUES(?,?,?,NULL,NULL,NULL,NULL,0)", (oid, source, slug))
        return self._obj(c, oid)

    def _advance(self, c, o, working, accepted, seen, *, reviewed=None):
        cur = c.execute("UPDATE kc_objects SET working=?,accepted=?,seen=?,reviewed=?,generation=generation+1 WHERE id=? AND generation=?",
                  (working, accepted, seen, reviewed if reviewed is not None else o["reviewed"], o["id"], o["generation"]))
        if cur.rowcount != 1:
            raise Conflict("concurrent modification")
        return self._obj(c, o["id"])

    def _request(self, op, actor, data):
        if not isinstance(op, str) or not 1 <= len(op) <= 128 or not isinstance(actor, str) or not actor.strip() or len(actor) > 200:
            raise ValueError("operation id and actor required")
        return digest(canonical({"actor": actor, "data": data}).encode("ascii"))

    def _prior(self, c, op, request):
        row = c.execute("SELECT request,result FROM kc_events WHERE op=?", (op,)).fetchone()
        if row:
            if row[0] != request:
                raise Conflict("operation id reused")
            return json.loads(row[1])
        return None

    def _event(self, c, op, req, action, old, new, actor, remote=None, **extra):
        result = dict(new, **extra)
        c.execute("INSERT INTO kc_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (op, old["id"], req, action, old["working"], new["working"], old["accepted"],
                   new["accepted"], remote, actor, stamp(), canonical(result)))
        return result

    def _local_revision(self, c, o, body, meta, deleted, assets, remote=None):
        if type(deleted) is not bool:
            raise ValueError("invalid deletion flag")
        e = dict(origin="local", object_id=o["id"], nonce=uuid4().hex, parent=o["working"],
                 merged_remote=remote, body_sha=digest(text(body)), meta=metadata(meta), deleted=deleted)
        return self._insert(c, o["id"], e, body, assets)

    def create_local(self, body, meta, *, op, actor, assets=None):
        body = text(body)
        meta = metadata(meta)
        req = self._request(op, actor, ["create", digest(body), meta])
        with self._tx() as c:
            prior = self._prior(c, op, req)
            if prior is not None:
                return prior
            o = self._new(c, "local", uuid4().hex)
            rid = self._local_revision(c, o, body, meta, False, assets or {})
            n = self._advance(c, o, rid, None, None)
            return self._event(c, op, req, "create", o, n, actor)

    def stage(self, source, slug, version, parent, body, meta, expected_revision, *, deleted=False, assets=None):
        e = remote_envelope(source, slug, version, parent, body, meta, deleted)
        rid = revision_id(e)
        if rid != expected_revision:
            raise Conflict("remote manifest digest mismatch")
        with self._tx() as c:
            row = c.execute("SELECT * FROM kc_objects WHERE source=? AND slug=?", (source, slug)).fetchone()
            o = dict(row) if row else self._new(c, source, slug)
            if c.execute("SELECT 1 FROM kc_revisions WHERE id=? AND object_id=?", (rid, o["id"])).fetchone():
                self._rev(c, o["id"], rid)
                return o
            previous = self._rev(c, o["id"], o["seen"])
            if previous is not None:
                if version != previous["version"]+1 or parent != o["seen"] or e["meta"]["kind"] != previous["meta"]["kind"]:
                    raise Conflict("remote history gap, fork or kind change")
            elif version != 1 or deleted:
                raise Conflict("first revision required")
            self._insert(c, o["id"], e, body, assets or {})
            c.execute("INSERT INTO kc_stage_events VALUES(?,?,?,?)", (rid, o["id"], o["seen"], stamp()))
            return self._advance(c, o, o["working"], o["accepted"], rid)

    def _plan(self, c, o, reconsider=False):
        remote = self._rev(c, o["id"], o["seen"])
        local = self._rev(c, o["id"], o["working"])
        base = self._rev(c, o["id"], o["accepted"])
        # Accepted revision must be on the fully validated remote chain.
        cursor = o["seen"]
        while cursor != o["accepted"] and cursor is not None:
            e = self._rev(c, o["id"], cursor)
            if e["origin"] != "remote" or e["source"] != o["source"] or e["slug"] != o["slug"]:
                raise Conflict("unbound remote history")
            parent = e["parent"]
            if parent is not None:
                p = self._rev(c, o["id"], parent)
                if p["origin"] != "remote" or p["version"]+1 != e["version"]:
                    raise Conflict("broken remote chain")
            elif e["version"] != 1:
                raise Conflict("missing remote parent")
            cursor = parent
        if cursor != o["accepted"]:
            raise Conflict("accepted base not in remote history")
        def content(e):
            return None if e is None else (e["body_sha"], e["meta"], e["deleted"])
        if local and local["deleted"]:
            state, choices = "local_tombstone", []
        elif not remote or o["seen"] == o["accepted"]:
            state, choices = "no_update", []
        elif o["reviewed"] == o["seen"] and not reconsider:
            state, choices = "reviewed_local", []
        elif remote["deleted"]:
            state, choices = "deletion_review", ["keep_local"] if local else []
        elif local is None or content(local) == content(base):
            state, choices = "remote_only", ["take_remote", "keep_local"]
        elif content(local) == content(remote):
            state, choices = "same_content", ["take_remote", "keep_local"]
        else:
            state, choices = "diverged", ["keep_local", "take_remote", "merge_draft", "save_separate"]
        if "save_separate" in choices and c.execute("SELECT 1 FROM kc_events WHERE object_id=? AND remote=? AND action='save_separate'", (o["id"], o["seen"])).fetchone():
            choices.remove("save_separate")
        return dict(object_id=o["id"], generation=o["generation"], base=o["accepted"], local=o["working"], reconsider=reconsider,
                    remote=o["seen"], state=state, choices=choices,
                    approval_required=bool(remote and (remote["meta"]["kind"]=="sop" or remote["meta"]["review"]!="verified")))

    def preview(self, oid, *, reconsider=False):
        if type(reconsider) is not bool:
            raise ValueError("invalid reconsider flag")
        with self._tx() as c:
            return self._plan(c, self._obj(c, oid), reconsider)

    def resolve(self, plan, choice, *, op, actor, approved=False, body=None, meta=None, assets=None):
        if type(approved) is not bool or type(plan) is not dict or type(plan.get("reconsider")) is not bool:
            raise ValueError("invalid approval/preview")
        if choice == "merge_draft":
            body, meta = text(body), metadata(meta)
        elif body is not None or meta is not None or assets:
            raise ValueError("unexpected draft payload")
        req = self._request(op, actor, ["resolve", plan, choice, approved, digest(body) if body is not None else None, meta])
        with self._tx() as c:
            prior = self._prior(c, op, req)
            if prior is not None:
                return prior
            o = self._obj(c, plan["object_id"])
            actual = self._plan(c, o, plan["reconsider"])
            if actual != plan or choice not in actual["choices"]:
                raise Conflict("stale or invalid preview")
            remote = self._rev(c, o["id"], o["seen"])
            if choice != "keep_local" and actual["approval_required"] and not approved:
                raise Conflict("explicit review required")
            working, accepted = o["working"], o["accepted"]
            extra = {}
            if choice == "take_remote":
                working = accepted = o["seen"]
            elif choice == "merge_draft":
                if not approved:
                    raise Conflict("merged draft requires confirmation")
                if meta["kind"] != remote["meta"]["kind"]:
                    raise Conflict("draft kind change")
                working = self._local_revision(c, o, body, meta, False, assets or {}, o["seen"])
                accepted = o["seen"]
            elif choice == "save_separate":
                other = self._new(c, "local", uuid4().hex)
                new_id = self._local_revision(c, other, self._blob(c, remote["body_sha"]), remote["meta"], False, {}, o["seen"])
                self._advance(c, other, new_id, None, None)
                extra["separate_id"] = other["id"]
            n = self._advance(c, o, working, accepted, o["seen"], reviewed=o["seen"])
            return self._event(c, op, req, choice, o, n, actor, o["seen"], **extra)

    def edit(self, oid, generation, body, meta, *, op, actor, deleted=False, assets=None):
        body, meta = text(body), metadata(meta)
        if type(deleted) is not bool or type(generation) is not int:
            raise ValueError("invalid edit flags")
        req = self._request(op, actor, ["edit", oid, generation, digest(body), meta, deleted])
        with self._tx() as c:
            prior = self._prior(c, op, req)
            if prior is not None:
                return prior
            o = self._obj(c, oid)
            old = self._rev(c, oid, o["working"])
            if o["generation"] != generation or old is None or old["deleted"] or old["meta"]["kind"] != meta["kind"]:
                raise Conflict("stale edit, tombstone or kind change")
            if deleted and (digest(body) != old["body_sha"] or meta != old["meta"]):
                raise Conflict("deletion must preserve current content")
            rid = self._local_revision(c, o, body, meta, deleted, assets or {})
            n = self._advance(c, o, rid, o["accepted"], o["seen"])
            return self._event(c, op, req, "delete" if deleted else "edit", o, n, actor)

    def restore(self, oid, generation, target, *, op, actor, approved=False):
        if type(generation) is not int or type(approved) is not bool:
            raise ValueError("invalid restore flags")
        req = self._request(op, actor, ["restore", oid, generation, target, approved])
        with self._tx() as c:
            prior = self._prior(c, op, req)
            if prior is not None:
                return prior
            o = self._obj(c, oid)
            if o["generation"] != generation:
                raise Conflict("stale restore")
            # A staged/unapproved remote is not an historical working revision.
            row = c.execute("SELECT 1 FROM kc_events WHERE object_id=? AND (old_working=? OR new_working=?)",
                            (oid, target, target)).fetchone()
            if not row and o["working"] != target:
                raise Conflict("target was never working")
            e = self._rev(c, oid, target)
            if e is None or e["deleted"]:
                raise Conflict("restore requires live historical revision")
            if e["meta"]["kind"]=="sop" and not approved:
                raise Conflict("SOP restoration requires confirmation")
            rid = self._local_revision(c, o, self._blob(c, e["body_sha"]), e["meta"], False, {})
            n = self._advance(c, o, rid, o["accepted"], o["seen"])
            return self._event(c, op, req, "restore", o, n, actor)

    def annotate(self, oid, revision, body):
        value = text(body).decode("utf-8")
        with self._tx() as c:
            self._rev(c, oid, revision)
            aid = uuid4().hex
            c.execute("INSERT INTO kc_annotations VALUES(?,?,?,?)", (aid, oid, revision, value))
            return aid

    def get(self, oid, revision=None):
        with self._tx() as c:
            o = self._obj(c, oid)
            rid = revision or o["working"]
            e = self._rev(c, oid, rid)
            return dict(o, revision=e, body=None if e is None else self._blob(c, e["body_sha"]))

    def history(self, oid):
        with self._tx() as c:
            self._obj(c, oid)
            ids = [r[0] for r in c.execute("SELECT id FROM kc_revisions WHERE object_id=? ORDER BY rowid", (oid,))]
            return [(rid, self._rev(c, oid, rid)) for rid in ids]

    def annotations(self, oid):
        with self._tx() as c:
            self._obj(c, oid)
            return [dict(r) for r in c.execute("SELECT * FROM kc_annotations WHERE object_id=? ORDER BY rowid", (oid,))]

    def events(self, oid):
        with self._tx() as c:
            self._obj(c, oid)
            return [dict(r) for r in c.execute("SELECT * FROM kc_events WHERE object_id=? ORDER BY rowid", (oid,))]
