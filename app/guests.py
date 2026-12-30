"""Repos that guests share through the GitHub App. Read-only, capped, and deleted when access ends."""
import base64, json, os, re, shutil, subprocess, threading, time, traceback, urllib.error

import collector
from collector import DATA, GUEST_MB, INCLUDE_FORKS, REPO_FIELDS, TooBig, api, connect, cred

APP_DIR = f"{DATA}/app"
MAX_REPOS, KEEP_DAYS, FREE_GB = 50, 30, 20
READ = {p: "read" for p in ("contents", "metadata", "issues", "pull_requests")}
NODES_Q = "query($ids:[ID!]!){nodes(ids:$ids){... on Repository{%s}}}" % REPO_FIELDS


def app():
    """The GitHub App's settings, or None before it is created."""
    try:
        with open(f"{APP_DIR}/app.json") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save_app(d):
    os.makedirs(APP_DIR, mode=0o700, exist_ok=True)
    keep = {k: d[k] for k in ("id", "slug", "client_id", "client_secret")}
    for name, text in (("key.pem", d["pem"]), ("app.json", json.dumps(keep))):  # app.json last: it marks the app as ready
        fd = os.open(f"{APP_DIR}/{name}.new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(f"{APP_DIR}/{name}.new", f"{APP_DIR}/{name}")


def listing(db):
    """The guest list, with how many of the owner's repos each guest can see. What they added stays private."""
    return [dict(r) for r in db.execute("""SELECT g.id, g.login, g.added, g.seen, (SELECT count(*) FROM viewers v
        JOIN repos r ON r.id=v.repo WHERE v.person=g.id AND r.inst=0) repos FROM guests g ORDER BY g.login COLLATE NOCASE""")]


def add(login, owner_id):
    """Put a GitHub user on the list. Raises ValueError with a message for the owner."""
    login = login.strip().removeprefix("https://github.com/").strip("@/ ")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", login):
        raise ValueError("That isn’t a GitHub username. Use letters, numbers and hyphens only.")
    try:
        u = api(f"users/{login}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError(f"GitHub has no user called {login}. Check the spelling.") from None
        raise
    if u.get("type") != "User":
        raise ValueError(f"{u['login']} is an organization. Add its members one by one.")
    if str(u["id"]) == owner_id:
        raise ValueError("That’s you. You can always sign in.")
    with connect() as db:
        if db.execute("SELECT 1 FROM guests WHERE id=?", (str(u["id"]),)).fetchone():
            raise ValueError(f"{u['login']} is already on the list.")
        db.execute("INSERT INTO guests(id,login,added) VALUES(?,?,?)", (str(u["id"]), u["login"], int(time.time())))
    return u["login"]


def remove(uid):
    """Locked out at once; the next pass deletes the repos only they were sharing."""
    with connect() as db:
        for sql in ("DELETE FROM guests WHERE id=?", "DELETE FROM people WHERE id=?", "DELETE FROM links WHERE person=?",
                    "DELETE FROM aside WHERE person=?"):
            db.execute(sql, (uid,))


def app_jwt():
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=")
    now = int(time.time())
    body = enc(b'{"alg":"RS256","typ":"JWT"}') + b"." + enc(json.dumps(
        {"iat": now - 60, "exp": now + 540, "iss": str(app()["id"])}).encode())
    sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", f"{APP_DIR}/key.pem"],
                         input=body, capture_output=True, check=True, timeout=20).stdout
    return (body + b"." + enc(sig)).decode()


def pages(path, key=None):
    page, out = 1, []
    while page <= 20:
        got = api(f"{path}?per_page=100&page={page}")
        got = got[key] if key else got
        out += got
        if len(got) < 100:
            break
        page += 1
    return out


def link(db, person, installs):
    """Remember who signed in and which installations GitHub says they can reach."""
    db.execute("INSERT OR REPLACE INTO people VALUES(?,?)", (person, int(time.time())))
    db.execute("DELETE FROM links WHERE person=?", (person,))
    for i in installs:
        db.execute("INSERT OR IGNORE INTO installs(id,account,kind) VALUES(?,?,?)",
                   (i["id"], str(i["account"]["id"]), i["account"].get("type", "Organization")))
        db.execute("INSERT OR IGNORE INTO links VALUES(?,?)", (person, i["id"]))
    db.commit()


def disk(rid):
    size = 0
    for root, _, files in os.walk(f"{DATA}/git/{rid}.git"):
        size += sum(os.path.getsize(os.path.join(root, f)) for f in files)
    return size


def forget(db, rid):
    """Delete a guest's repo: rows and clone. Never touches the owner's."""
    if not db.execute("SELECT 1 FROM repos WHERE id=? AND inst!=0", (rid,)).fetchone():
        return
    db.execute("DELETE FROM changes WHERE commit_id IN (SELECT id FROM commits WHERE repo=?)", (rid,))
    for t in ("commits", "snapshot", "viewers", "todo", "traffic", "aside"):
        db.execute(f"DELETE FROM {t} WHERE repo=?", (rid,))
    db.execute("DELETE FROM repos WHERE id=? AND inst!=0", (rid,))
    db.commit()
    shutil.rmtree(f"{DATA}/git/{int(rid)}.git", ignore_errors=True)


class Guests:
    def __init__(self, own):
        self.own, self.wake, self.tokens = own, threading.Event(), {}
        self.refresh = float(os.environ.get("REFRESH_HOURS") or 6) * 3600

    def loop(self):
        cred.get = self.nobody
        while True:
            self.wake.clear()
            try:
                if app():
                    self.tick()
            except Exception:
                traceback.print_exc()
            finally:
                cred.get = self.nobody
            self.wake.wait(3600)

    @staticmethod
    def nobody():
        raise RuntimeError("no installation selected")

    def act(self, inst):
        """Use one installation's own read-only token for what follows."""
        def get():
            tok, until = self.tokens.get(inst, ("", 0))
            if until < time.time():
                cred.get = app_jwt
                try:
                    tok = api(f"app/installations/{inst}/access_tokens", {"permissions": READ})["token"]
                finally:
                    cred.get = get
                self.tokens[inst] = tok, time.time() + 2400
            return tok
        cred.get = get

    def tick(self):
        db = connect()
        try:
            self.run(db)
        finally:
            db.close()

    def run(self, db):
        cred.get = app_jwt
        live = {i["id"]: i for i in pages("app/installations") if not i.get("suspended_at")}
        db.execute("DELETE FROM people WHERE seen<?", (int(time.time()) - KEEP_DAYS * 86400,))
        db.execute("""DELETE FROM people WHERE id NOT IN (SELECT id FROM guests)
                      AND id!=(SELECT v FROM kv WHERE k='owner_id')""")
        db.execute("DELETE FROM links WHERE person NOT IN (SELECT id FROM people)")
        for r in db.execute("SELECT id FROM installs").fetchall():
            if r["id"] not in live:
                db.execute("DELETE FROM links WHERE inst=?", (r["id"],))
        db.execute("DELETE FROM installs WHERE id NOT IN (SELECT inst FROM links)")
        db.commit()
        # One person's limit covers their account and the organizations they were first to connect
        payers = {}
        for i in db.execute("""SELECT i.id, i.account, i.kind, (SELECT person FROM links WHERE inst=i.id ORDER BY rowid LIMIT 1) first
                               FROM installs i ORDER BY i.id""").fetchall():
            payers.setdefault(i["account"] if i["kind"] == "User" else i["first"], []).append(i)
        chosen, unread = {}, set()
        for payer, installs in payers.items():
            found = []
            for i in installs:
                try:
                    self.act(i["id"])
                    found += [(i, r) for r in pages("installation/repositories", "repositories")]
                except Exception as e:  # GitHub trouble is no reason to delete anything
                    unread.add(i["id"])
                    print(f"[guests] installation {i['id']}: {type(e).__name__}")
            found.sort(key=lambda x: x[1]["pushed_at"] or "", reverse=True)
            n = kb = 0
            left = {i["id"]: 0 for i in installs}
            for i, r in found:
                if r["fork"] and not INCLUDE_FORKS or not r["size"] or r.get("disabled"):
                    continue
                if db.execute("SELECT 1 FROM repos WHERE id=? AND inst=0 AND status!='gone'", (r["id"],)).fetchone():
                    continue  # already read with the owner's token
                if n >= MAX_REPOS or kb + r["size"] > GUEST_MB * 1024:
                    left[i["id"]] += 1
                    continue
                n += 1; kb += r["size"]
                chosen[r["id"]] = (i, r, payer)
            db.executemany("UPDATE installs SET skipped=? WHERE id=?", [(v, k) for k, v in left.items() if k not in unread])
            db.commit()
        for r in db.execute("SELECT id, inst FROM repos WHERE inst!=0").fetchall():
            if r["id"] not in chosen and r["inst"] not in unread:
                forget(db, r["id"])
        # Addresses only seen in deleted repos go too
        db.execute("""DELETE FROM identity WHERE email NOT IN (SELECT email FROM commits)
                      AND login!=(SELECT lower(v) FROM kv WHERE k='login')""")
        db.commit()

        rows = {r["id"]: r for r in db.execute("SELECT id, pushed_at, checked FROM repos WHERE inst!=0")}
        now = time.time()
        due = [rid for rid, (i, r, _) in chosen.items() if rid not in rows or rows[rid]["pushed_at"] != r["pushed_at"]
               or rows[rid]["checked"] < now - self.refresh]
        nodes = {}
        for inst in {chosen[rid][0]["id"] for rid in due}:
            self.act(inst)
            ids = [chosen[rid][1]["node_id"] for rid in due if chosen[rid][0]["id"] == inst]
            try:
                for k in range(0, len(ids), 50):
                    got = (api("graphql", {"query": NODES_Q, "variables": {"ids": ids[k:k + 50]}}).get("data") or {}).get("nodes") or []
                    nodes |= {x["databaseId"]: x for x in got if x}
            except Exception as e:
                print(f"[guests] installation {inst}: {type(e).__name__}")
        due = [rid for rid in due if rid in nodes]
        for rid in due:  # list them first, so people see what is on its way
            i, r, _ = chosen[rid]
            if rid not in rows:
                self.own.upsert(db, nodes[rid] | {"pushedAt": ""}, i["id"])  # stays due until it has been read
                db.commit()
                self.act(i["id"])
                self.own.sync_access(db, rid, r["full_name"], i["account"] if i["kind"] == "User" else None)
        due.sort(key=lambda rid: (rid in rows, chosen[rid][1]["size"]))  # new and small first
        for rid in due:
            i, r, payer = chosen[rid]
            self.act(i["id"])
            self.one(db, rid, nodes[rid], r, i, sum(disk(x) for x, c in chosen.items() if c[2] == payer and x != rid))
            if self.wake.is_set():  # someone new is waiting: start over, finished repos are no longer due
                return
        for i in {c[0]["id"] for c in chosen.values()} | {i["id"] for g in payers.values() for i in g} - unread:
            db.execute("UPDATE installs SET synced=? WHERE id=?", (int(now), i))
        db.commit()

    def one(self, db, rid, n, r, i, used):
        status, error, name = "ok", "", n["nameWithOwner"]
        try:
            if shutil.disk_usage(DATA).free < FREE_GB * 1e9:
                raise TooBig("the server is full")
            self.own.sync_access(db, rid, name, i["account"] if i["kind"] == "User" else None)
            if not n["defaultBranchRef"]:
                status = "empty"
            else:
                self.own.sync_repo(db, rid, name, n["defaultBranchRef"]["name"], None)
                if used + disk(rid) > GUEST_MB * 1048576 * 1.1:
                    raise TooBig("over the storage limit")
            self.own.sync_todo(db, rid, n)
        except TooBig as e:
            db.rollback()
            status, error = "limit", str(e)
            db.execute("DELETE FROM changes WHERE commit_id IN (SELECT id FROM commits WHERE repo=?)", (rid,))
            for t in ("commits", "snapshot", "todo"):
                db.execute(f"DELETE FROM {t} WHERE repo=?", (rid,))
            db.execute("UPDATE repos SET refs_hash='' WHERE id=?", (rid,))
            shutil.rmtree(f"{DATA}/git/{int(rid)}.git", ignore_errors=True)
        except Exception as e:
            db.rollback()
            status, error = "error", "Couldn't be read from GitHub"
            print(f"[guests] repo {rid}: {type(e).__name__}")  # no names or contents of guests' repos in the log
        self.own.upsert(db, n, i["id"])
        db.execute("UPDATE repos SET status=?, error=?, pushed_at=?, checked=? WHERE id=? AND inst!=0",
                   (status, error, r["pushed_at"], int(time.time()) + (7 * 86400 if status == "limit" else 0), rid))
        db.commit()
