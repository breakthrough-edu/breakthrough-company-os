"""A synthetic WhatsApp Desktop database, for dev/watcher-accept.py only.

Built from the table and column structure of the real one (read with PRAGMA table_info only, never
a row): the columns the Watcher's reader names, plus a few it does not, so a reader that asked for
more than it should would still find them. Every row here is made up.
"""
import os
import sqlite3
import time

CORE_EPOCH = 978307200  # 2001-01-01 UTC, Core Data's zero

SCHEMA = """
CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, ZCONTACTJID VARCHAR, ZPARTNERNAME VARCHAR,
  ZSESSIONTYPE INTEGER, ZLASTMESSAGEDATE TIMESTAMP, ZUNREADCOUNT INTEGER);
CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, ZCHATSESSION INTEGER, ZMEMBERJID VARCHAR,
  ZCONTACTNAME VARCHAR, ZFIRSTNAME VARCHAR, ZISADMIN INTEGER);
CREATE TABLE ZWAMEDIAITEM (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, ZMESSAGE INTEGER, ZMEDIALOCALPATH VARCHAR,
  ZTITLE VARCHAR, ZFILESIZE INTEGER, ZMEDIAURL VARCHAR);
CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, ZCHATSESSION INTEGER, ZGROUPMEMBER INTEGER,
  ZMEDIAITEM INTEGER, ZMESSAGETYPE INTEGER, ZGROUPEVENTTYPE INTEGER, ZISFROMME INTEGER, ZMESSAGEDATE TIMESTAMP,
  ZFROMJID VARCHAR, ZTOJID VARCHAR, ZPUSHNAME VARCHAR, ZSTANZAID VARCHAR, ZTEXT VARCHAR, ZSTARRED INTEGER);
CREATE TABLE ZWAPROFILEPUSHNAME (Z_PK INTEGER PRIMARY KEY, ZJID VARCHAR, ZPUSHNAME VARCHAR);
"""


class Chat:
    def __init__(self, path, media_root):
        self.path, self.media_root = path, media_root
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.makedirs(media_root, exist_ok=True)
        new = not os.path.exists(path)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        if new:
            self.db.executescript(SCHEMA)
        self.n = 0

    def session(self, jid, name, kind=1):
        cur = self.db.execute("INSERT INTO ZWACHATSESSION (ZCONTACTJID, ZPARTNERNAME, ZSESSIONTYPE) VALUES (?, ?, ?)", (jid, name, kind))
        self.db.commit()
        return cur.lastrowid

    def member(self, session, jid, name):
        cur = self.db.execute("INSERT INTO ZWAGROUPMEMBER (ZCHATSESSION, ZMEMBERJID, ZCONTACTNAME) VALUES (?, ?, ?)", (session, jid, name))
        self.db.commit()
        return cur.lastrowid

    def message(self, session, text="", kind=0, member=None, media=None, mine=0, gev=0, when=None, title=None, file_bytes=None):
        self.n += 1
        stanza = "ST%08d%04d" % (int(time.time()) % 100000000, self.n)
        media_pk = None
        if media is not None:
            if file_bytes is not None:
                full = os.path.join(self.media_root, media)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as fh:
                    fh.write(file_bytes)
            cur = self.db.execute("INSERT INTO ZWAMEDIAITEM (ZMEDIALOCALPATH, ZTITLE, ZFILESIZE) VALUES (?, ?, ?)",
                                  (media, title, len(file_bytes or b"")))
            media_pk = cur.lastrowid
        when = (when or time.time()) - CORE_EPOCH
        cur = self.db.execute(
            "INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZGROUPMEMBER, ZMEDIAITEM, ZMESSAGETYPE, ZGROUPEVENTTYPE, ZISFROMME, "
            "ZMESSAGEDATE, ZSTANZAID, ZTEXT) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session, member, media_pk, kind, gev, mine, when, stanza, text))
        self.db.commit()
        return cur.lastrowid, stanza

    def edit(self, pk, text):
        self.db.execute("UPDATE ZWAMESSAGE SET ZTEXT = ? WHERE Z_PK = ?", (text, pk))
        self.db.commit()

    def delete(self, pk):
        self.db.execute("DELETE FROM ZWAMESSAGE WHERE Z_PK = ?", (pk,))
        self.db.commit()

    def close(self):
        self.db.close()
