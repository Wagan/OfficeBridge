# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 23.12.2026
"""Publication and accounting shared by the HTTP API and DAV workers."""
from contextlib import contextmanager
import os
import threading

from . import objects, store
from .store import check, entry, log, transaction


def advance(db):
    db.execute("UPDATE settings SET revision=revision+1")


class Exchange:
    def __init__(self, path, quota, maximum):
        self.path, self.root = path, path.parent / "objects"
        self.quota, self.maximum = quota, maximum
        with transaction(path) as db:
            self.held = objects.reserved(self.root, db)
        self.deferred = {}
        self.accounting = threading.Lock()
        self.writer = threading.Lock()
        self.uploading = False
        self.dav = None

    @contextmanager
    def mutation(self):
        # Never wait for a WSGI thread on the ASGI event loop.
        check(self.writer.acquire(False), "error.upload_busy", 429)
        try:
            yield
        finally:
            self.writer.release()

    def reserved(self):
        with self.accounting:
            for item in list(self.deferred):
                if not os.path.lexists(item):
                    del self.deferred[item]
            return self.held + sum(self.deferred.values())

    def dispose(self, removed):
        failed = False
        for item, receipt, length in removed:
            objects.discard(item)
            if os.path.lexists(item):
                with self.accounting:
                    self.deferred[item] = length
                failed = True
            else:
                objects.discard(receipt)
        if failed:
            with transaction(self.path) as db:
                log(db, "[system]", "audit.deferred")
        return not failed

    @contextmanager
    def pending(self):
        marker = None
        try:
            with objects.Pending(self.root) as obj:
                candidate = objects.directory(self.root.parent / "pending") / obj.temp.name
                candidate.touch(mode=0o600, exist_ok=False)
                marker = candidate
                yield obj
        finally:
            if marker is not None and not os.path.lexists(obj.temp):
                objects.discard(marker)

    def publish(self, obj, parent, name, replace, authorize, action=None):
        """Revalidate the caller and target inside the final write transaction."""
        old_key = None
        sha = obj.sha.hexdigest()
        with transaction(self.path) as db:
            actor = authorize(db)
            check(obj.size <= self.maximum, "error.size", 413)
            check(store.used(db) + self.reserved() + obj.size <= self.quota, "error.quota", 413)
            if replace:
                old = entry(db, replace)
                check(not old["folder"] and old["name"] == name and old["parent"] == parent,
                      "error.target", 409)
                old_key = old["object_key"]
                old_size = objects.regular(objects.location(self.root, old_key)).st_size
                retired = objects.track(self.root, old_key, old["sha"])
                db.execute("""UPDATE entries SET object_key=?,size=?,sha=?,modified=unixepoch()
                              WHERE id=?""", (obj.key, obj.size, sha, replace))
                key = replace
            else:
                store.create(db, parent, name, obj.key, sha, obj.size)
                key = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            advance(db)
            log(db, actor, action or ("audit.replace" if replace else "audit.upload"), name)
            published = objects.track(self.root, obj.key, sha)
            obj.publish()
        objects.discard(published)
        if old_key:
            self.dispose([(objects.location(self.root, old_key), retired, old_size)])
        return key
