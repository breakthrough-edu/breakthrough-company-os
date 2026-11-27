"""adapters.py: where a Pipe reads its source. One interface, two adapters in v1.

THE INTERFACE (everything an adapter has to do)

    class MyAdapter:
        label = "<software> through <how>"       # for log lines, never data
        def batches(self):                        # yields Batch objects, oldest first
            ...

    Batch(rows, complete, label, done=None, failed=None)
      rows      list of {source column name: value}. Values are str, int,
                float, bool, None, or datetime.datetime (naive means the
                Data Hub's own time zone; aware is converted).
      complete  True when the batch lists every record the software holds
                (a whole export, a full table read): a Mirror row missing
                from it gets a Sync Note. False when it lists only what
                changed: nothing is said about rows it does not mention.
      label     words for the log and the run line (a file name, a table).
      done(summary) / failed(reason)
                called by the Pipe after every write of the batch read back,
                or after it stopped. A file adapter moves its file here.

    An adapter never writes to Lark, never decides what changed, and never
    reads the Mirror: the Pipe does all of that, the same way for every route.

V1 SHIPS (an adapter is added only when a student needs one)
    FileAdapter       routes auto-export and manual-export: CSV and XLSX
                      dropped into a fixed folder.
    LarkBaseAdapter   route api: a Base in another Lark tenant or app, read
                      with lark-cli under that app's own identity.
A new adapter is one class here plus one branch in pipe.py's make_adapter.
"""
import csv
import datetime
import hashlib
import io
import json
import os
import shutil

import xlsx_reader

FILE_SUFFIXES = (".csv", ".xlsx")


class SourceError(Exception):
    """The source could not be read. The message is plain words, no data."""


class Batch:
    def __init__(self, rows, complete, label, done=None, failed=None):
        self.rows, self.complete, self.label = rows, complete, label
        self._done, self._failed = done, failed

    def done(self, summary):
        if self._done:
            self._done(summary)

    def failed(self, reason):
        if self._failed:
            self._failed(reason)


def _table(header, body, label):
    names = [("" if h is None else str(h)).strip() for h in header]
    seen = set()
    for n in names:
        if not n:
            continue
        if n in seen:
            raise SourceError("%s has two columns named '%s'" % (label, n))
        seen.add(n)
    rows = []
    for raw in body:
        if not raw or all(v is None or (isinstance(v, str) and not v.strip()) for v in raw):
            continue
        row = {}
        for i, n in enumerate(names):
            if n:
                v = raw[i] if i < len(raw) else None
                row[n] = v.strip() if isinstance(v, str) else v
        rows.append(row)
    return rows


def read_csv(path):
    data = open(path, "rb").read()
    label = os.path.basename(path)
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise SourceError("%s is saved as UTF-16; export it again as CSV UTF-8" % label)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SourceError("%s is not UTF-8 text; export it again as CSV UTF-8" % label)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    lines = list(csv.reader(io.StringIO(text), dialect))
    if not lines:
        raise SourceError("%s is empty" % label)
    return _table(lines[0], lines[1:], label)


def read_xlsx(path):
    label = os.path.basename(path)
    try:
        lines = xlsx_reader.read_xlsx(path)
    except xlsx_reader.XlsxError as exc:
        raise SourceError("%s: %s" % (label, exc))
    while lines and not lines[0]:
        lines.pop(0)
    if not lines:
        raise SourceError("%s has no rows" % label)
    return _table(lines[0], lines[1:], label)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _free_name(folder, name):
    base, ext = os.path.splitext(name)
    cand, n = os.path.join(folder, name), 2
    while os.path.exists(cand):
        cand = os.path.join(folder, "%s (%d)%s" % (base, n, ext))
        n += 1
    return cand


class FileAdapter:
    """Export files dropped into one folder (auto-export and manual-export).

    A file is read only once it has settled (not modified for settle_seconds)
    and its SHA-256 is the same before and after the read, so a file still
    being written is never half copied. A file whose content was copied
    before is moved to Copied/ and writes nothing: identity is the content,
    never the name. After its rows are written and read back the file moves
    to Copied/; nothing is ever deleted. A file that fails stays for the next
    run, and after `give_up` failed runs it moves to Needs a look/.
    """

    def __init__(self, drop, copied, needs_look, ledger_path, settle_seconds=120,
                 give_up=3, now=None, log=None):
        self.drop, self.copied, self.needs_look = drop, copied, needs_look
        self.ledger_path, self.settle, self.give_up = ledger_path, settle_seconds, give_up
        self.now = now or (lambda: datetime.datetime.now().timestamp())
        self.log = log or (lambda *a, **k: None)
        self.label = "files dropped into %s" % drop
        self.notes = []   # plain lines for the run summary (skipped, same file, waiting)

    def _ledger(self):
        if os.path.exists(self.ledger_path):
            with open(self.ledger_path) as fh:
                return json.load(fh)
        return {"copied": {}, "failures": {}}

    def _save(self, ledger):
        tmp = self.ledger_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(ledger, fh, indent=1, sort_keys=True)
        os.replace(tmp, self.ledger_path)

    def _move(self, path, folder, name=None):
        os.makedirs(folder, exist_ok=True)
        dest = _free_name(folder, name or os.path.basename(path))
        shutil.move(path, dest)
        return dest

    def candidates(self):
        if not os.path.isdir(self.drop):
            raise SourceError("the drop folder %s is missing" % self.drop)
        files = []
        for name in os.listdir(self.drop):
            path = os.path.join(self.drop, name)
            if name.startswith(".") or not os.path.isfile(path):
                continue
            if not name.lower().endswith(FILE_SUFFIXES):
                self.notes.append("ignored %s (only .csv and .xlsx are read)" % name)
                continue
            files.append(path)
        return sorted(files, key=lambda p: (os.path.getmtime(p), p))

    def batches(self):
        for path in self.candidates():
            name = os.path.basename(path)
            if self.now() - os.path.getmtime(path) < self.settle:
                self.notes.append("waiting for %s to finish (changed less than %d seconds ago)" % (name, self.settle))
                continue
            digest = sha256(path)
            ledger = self._ledger()
            stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
            if digest in ledger["copied"]:
                first = ledger["copied"][digest]
                base, ext = os.path.splitext(name)
                self._move(path, self.copied, "%s %s (same file as %s)%s" % (stamp, base, first["at"][:10], ext))
                self.notes.append("%s is the same file as one copied on %s; moved to Copied, nothing written"
                                  % (name, first["at"][:10]))
                self.log("same_file", file=name)
                continue
            try:
                rows = read_xlsx(path) if name.lower().endswith(".xlsx") else read_csv(path)
            except SourceError as exc:
                self._fail(path, digest, str(exc))
                raise
            if sha256(path) != digest:
                raise SourceError("%s changed while it was being read; it is read again next run" % name)

            def done(summary, path=path, digest=digest, name=name, stamp=stamp):
                led = self._ledger()
                led["copied"][digest] = {"name": name, "at": datetime.datetime.now().isoformat(timespec="seconds"),
                                         "rows": summary.get("rows")}
                led["failures"].pop(digest, None)
                self._save(led)
                try:
                    self._move(path, self.copied, "%s %s" % (stamp, name))
                except OSError as exc:
                    # A failed move is its own event: the copy is done and the
                    # ledger knows the file, so the next run moves it as "same file".
                    self.notes.append("%s was copied but could not be moved to Copied (%s)" % (name, exc))
                    self.log("move_failed", file=name)

            def failed(reason, path=path, digest=digest):
                self._fail(path, digest, reason)

            yield Batch(rows, True, name, done, failed)

    def _fail(self, path, digest, reason):
        ledger = self._ledger()
        n = ledger["failures"].get(digest, 0) + 1
        ledger["failures"][digest] = n
        self._save(ledger)
        if n >= self.give_up and os.path.exists(path):
            self._move(path, self.needs_look)
            self.notes.append("%s failed %d runs in a row and moved to Needs a look" % (os.path.basename(path), n))


class LarkBaseAdapter:
    """Route api through lark-cli: a table in a Base of another Lark tenant
    or app, read whole with that app's own identity. `lark` is a
    runner bound to the source app's token, never the Pipe's own."""

    def __init__(self, lark, base, table, label):
        self.lark, self.base, self.table = lark, base, table
        self.label = label
        self.notes = []

    def batches(self):
        rows, offset = [], 0
        while True:
            data = self.lark.run(["base", "+record-list", "--base-token", self.base, "--table-id", self.table,
                                  "--limit", "200", "--offset", str(offset), "--format", "json"])
            names = data.get("fields") or []
            matrix = data.get("data") or []
            if not isinstance(names, list) or not isinstance(matrix, list):
                raise SourceError("the source table answered in a shape this Pipe does not read")
            for raw in matrix:
                rows.append({n: plain(v) for n, v in zip(names, raw)})
            if not data.get("has_more") or not matrix:
                break
            offset += len(matrix)
        yield Batch(rows, True, self.label)


def plain(value):
    """A Lark cell as a plain value: text segments joined, a one-option select
    as its option, people as their names, a datetime as its ISO text."""
    if isinstance(value, list):
        if not value:
            return None
        if all(isinstance(v, str) for v in value):
            return value[0] if len(value) == 1 else ", ".join(value)
        if all(isinstance(v, dict) for v in value):
            parts = [v.get("text") or v.get("name") or v.get("id") or "" for v in value]
            return "".join(parts) if all("text" in v for v in value) else ", ".join(p for p in parts if p)
    if isinstance(value, dict):
        return value.get("text") or value.get("name") or value.get("link") or json.dumps(value, sort_keys=True)
    return value
