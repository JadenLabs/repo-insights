"""JSON API, sign-in and static panel."""
import html, json, os, re, subprocess, sys, threading, time
from datetime import date, timedelta
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import auth
import guests
from collector import DATA, Collector, connect, git_env

STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/recap.js": ("recap.js", "text/javascript; charset=utf-8")}
OPEN = {"/style.css": ("style.css", "text/css; charset=utf-8"), "/icon.svg": ("icon.svg", "image/svg+xml"),
        "/public-sans.woff2": ("public-sans.woff2", "font/woff2")}  # needed by the sign-in page
PR_DAYS, BRANCH_DAYS, ISSUE_DAYS = 14, 14, 30
QUIET_FROM, QUIET_TO, QUIET_MIN = 28, 182, 10
collector = Collector()
visitors = guests.Guests(collector)


def sunday(d):
    return d - timedelta(days=(d.weekday() + 1) % 7)  # GitHub's weeks start on Sunday


def visible(user):
    """SQL condition on repos r, to the ones this person may see. The owner doesn't see what guests connect."""
    seen = "r.id IN (SELECT repo FROM viewers WHERE person=?)"
    return f"(r.inst=0 OR {seen})" if user["owner"] else seen, [user["id"]]


def meta(user):
    vis, va = visible(user)
    with connect() as db:
        kv = dict(db.execute("SELECT k,v FROM kv").fetchall())
        repos = [dict(r) for r in db.execute(
            f"SELECT id,name,owner,private,status,error FROM repos r WHERE {vis} ORDER BY name COLLATE NOCASE", va)]
        user = {**user, "commits": bool(db.execute(
            f"SELECT 1 FROM commits c JOIN repos r ON r.id=c.repo WHERE {vis} AND {Scope.mine} LIMIT 1",
            [*va, user["login"].lower()]).fetchone())}
        inst = db.execute("""SELECT count(*) n, sum(synced=0) fresh, max(synced) synced, sum(skipped) skipped
                             FROM installs WHERE id IN (SELECT inst FROM links WHERE person=?)""", [user["id"]]).fetchone()
    sync, app = dict(collector.state), guests.app()
    synced = int(kv.get("synced_at", 0))
    if not user["owner"]:  # their own progress; the owner's can name repos they can't see
        waiting = sum(r["status"] == "pending" for r in repos)
        sync = {"running": bool(app and (inst["fresh"] or waiting)), "done": len(repos) - waiting, "total": len(repos), "error": ""}
        synced = inst["synced"] or (synced if repos else 0)
    connect_url = f"https://github.com/apps/{app['slug']}/installations/new" if app and not user["owner"] else ""
    return {"user": user, "synced_at": synced, "sync": sync, "repos": repos, "connect": connect_url,
            "connected": bool(inst["n"]), "skipped": inst["skipped"] or 0, "can_set_up": user["owner"] and not app and auth.SAFE}


class Scope:
    """The filters every number on the page is counted with."""

    def __init__(self, q, user):
        arg = lambda k, default="": q.get(k, [default])[0]
        self.user, self.login = user, user["login"].lower()
        self.one = bool(arg("repo"))
        self.weeks = max(0, min(int(arg("weeks", "26")), 2000))
        self.code = arg("scope", "code") == "code"
        self.add, self.dele = ("c.code_add", "c.code_del") if self.code else ("c.all_add", "c.all_del")
        vis, va = visible(user)
        self.rw, self.ra = [vis], list(va)
        where, args = [], []
        if arg("branches", "default") == "default":
            where.append("c.on_default=1")
        if arg("who", "me") == "me":
            where.append(self.mine); args.append(self.login)
        if arg("repo"):
            self.rw.append("r.id=?"); self.ra.append(int(arg("repo")))
        else:
            # A commit copied between repos counts once
            if user["owner"]:
                where.append("c.dup=0")
            else:
                where.append("""NOT EXISTS (SELECT 1 FROM commits c2 JOIN repos r ON r.id=c2.repo
                                WHERE c2.sha=c.sha AND c2.id<c.id AND %s)""" % vis)
                args += va
            if arg("owner"):
                self.rw.append("r.owner=?"); self.ra.append(arg("owner"))
        self.where, self.args = where + self.rw, args + self.ra
        self.base = f"FROM commits c JOIN repos r ON r.id=c.repo WHERE {' AND '.join(self.where)}"

    mine = "c.email IN (SELECT email FROM identity WHERE login=?)"


BOT = re.compile(r"^(dependabot|renovate)|bot\]$")


def item_key(t):
    """What a person's snooze or ignore is stored under; bot updates are pull requests in the todo table."""
    return f"{t['kind']} {t['url']}"


def attention(db, s, today):
    """Repos with something waiting, minus what this person set aside. Uses today's state, not the selected range."""
    ago = lambda n: (today - timedelta(days=n)).isoformat()
    cond, items = f"{' AND '.join(s.rw)} AND r.archived=0 AND r.fork=0", {}
    aside = {(a["repo"], a["item"]): dict(a) for a in db.execute(
        "SELECT repo,item,title,url,until FROM aside WHERE person=? AND (until=0 OR until>?) ORDER BY until=0, until, rowid",
        (s.user["id"], int(time.time())))}
    repos = {r["id"]: dict(r) for r in db.execute(f"SELECT r.id,r.name,r.private,r.status,r.error FROM repos r WHERE {cond}", s.ra)}
    limits = {"pr": ago(PR_DAYS), "bot": ago(PR_DAYS), "branch": ago(BRANCH_DAYS), "issue": ago(ISSUE_DAYS)}
    for t in db.execute(f"SELECT t.* FROM todo t JOIN repos r ON r.id=t.repo WHERE {cond} ORDER BY t.updated DESC", s.ra):
        t = dict(t)
        t["key"], bot = item_key(t), BOT.search(t["author"] or "")
        if t["kind"] == "pr" and bot:
            t["kind"] = "bot"
        t["state"] = t["kind"]
        if t["updated"] > limits[t["kind"]]:  # fresh: only other people's work needs a look
            mine = (t["author"] or "").lower() == s.login
            t["state"] = "open" if bot or t["kind"] == "branch" else "new" if not mine else "mine" if t["kind"] == "pr" else "open"
        t["due"] = t["state"] not in ("mine", "open")
        items.setdefault(t.pop("repo"), []).append(t)
    for r in db.execute(f"""SELECT c.repo, max(c.day) last FROM commits c JOIN repos r ON r.id=c.repo
                            WHERE {cond} AND c.day<=? GROUP BY c.repo""", [*s.ra, today.isoformat()]):
        if ago(QUIET_TO) <= r["last"] <= ago(QUIET_FROM):
            since = (date.fromisoformat(r["last"]) - timedelta(weeks=12)).isoformat()
            n = db.execute("SELECT count(*) FROM commits WHERE repo=? AND day>?", (r["repo"], since)).fetchone()[0]
            if n >= QUIET_MIN:
                items.setdefault(r["repo"], []).append({"kind": "quiet", "state": "quiet", "key": "quiet", "updated": r["last"], "n": n, "due": True})
    out, hidden = [], set()
    for rid, r in repos.items():
        hidden |= {(rid, k) for k in ("*", *(t["key"] for t in items.get(rid, []))) if (rid, k) in aside}
        todo = [] if (rid, "*") in aside else [t for t in items.get(rid, []) if (rid, t["key"]) not in aside]
        if r["status"] == "error" and s.user["owner"]:
            todo.insert(0, {"kind": "sync", "state": "sync", "title": r["error"], "updated": today.isoformat(), "due": True})
        if any(t["state"] != "open" for t in todo) or (todo and s.one):  # a single repo also lists the rest of its fresh work
            out.append({"id": rid, "name": r["name"], "private": r["private"], "todo": todo})
    rank = {k: i for i, k in enumerate(("sync", "new", "pr", "branch", "issue", "bot", "quiet", "mine", "open"))}
    for r in out:
        r["due"] = any(t["due"] for t in r["todo"])
        r["state"] = min((t["state"] for t in r["todo"]), key=rank.get)
        r["updated"] = max(t["updated"] for t in r["todo"] if t["state"] == r["state"])
        r["todo"].sort(key=lambda t: rank[t["state"]])
    # Most urgent kind first; within a kind, the one touched last is the easiest to pick up again
    out.sort(key=lambda r: r["updated"], reverse=True)
    out.sort(key=lambda r: rank[r["state"]])
    # Only what is really being held back: a merged pull request leaves the list, whatever was set for it
    held = [{**a, "name": repos[a["repo"]]["name"]} for k, a in aside.items() if k in hidden]
    return {"repos": out, "aside": held, "checked": len(repos), "days": {"pr": PR_DAYS, "branch": BRANCH_DAYS, "issue": ISSUE_DAYS}}


def hues(db, user):
    """The five repos that get a color: the most lines in the last year, whatever the filters say."""
    vis, va = visible(user)
    if user["owner"]:
        vis, va = f"{vis} AND c.dup=0 AND {Scope.mine}", [*va, user["login"].lower()]
    return [r[0] for r in db.execute(
        f"""SELECT c.repo FROM commits c JOIN repos r ON r.id=c.repo WHERE {vis} AND c.on_default=1 AND c.day>=? GROUP BY c.repo ORDER BY sum(c.code_add) DESC LIMIT 5""",
        [*va, (date.today() - timedelta(weeks=52)).isoformat()])]


def largest(q, user):
    """The biggest commits of a period: weeks (or days, with unit=day) from `start` up to and including `last`."""
    s = Scope(q, user)
    start, last = (date.fromisoformat(q.get(k, [""])[0]) for k in ("start", "last"))
    limit, unit = int(q.get("limit", ["4"])[0]), q.get("unit", ["week"])[0]
    if not 1 <= limit <= 200 or unit not in ("day", "week"):
        raise ValueError
    ranged = f"{s.base} AND c.day>=? AND c.day<?"
    args = [*s.args, start.isoformat(), (last + timedelta(**{unit + "s": 1})).isoformat()]
    with connect() as db:
        return {"total": db.execute(f"SELECT count(*) {ranged}", args).fetchone()[0], "commits": [dict(r) for r in db.execute(
            f"""SELECT r.name repo, c.sha, c.day, c.author, c.subject, {s.add} adds, {s.dele} dels {ranged}
                ORDER BY {s.add}+{s.dele} DESC, c.ts DESC LIMIT ?""", [*args, limit])]}


@lru_cache(maxsize=512)
def on_branch(repo, refs, branch, paths):
    """Which of these paths the default branch holds now. `refs` only renews the cache after a push."""
    return set(subprocess.run(
        ["git", "--literal-pathspecs", f"--git-dir={DATA}/git/{repo}.git", "ls-tree", "-z", "--name-only", f"refs/heads/{branch}", "--", *paths],
        capture_output=True, check=True, timeout=5, env=git_env()).stdout.decode(errors="replace").split("\0"))


def locate(files):
    """Adds `here` to each file: on the default branch or not, None when the local copy can't tell."""
    groups = {}
    for f in files:
        groups.setdefault((f.pop("id"), f.pop("refs_hash"), f["branch"]), []).append(f)
    for key, group in groups.items():
        try:
            found = on_branch(*key, tuple(f["path"] for f in group)) if key[2] else None
        except (OSError, ValueError, subprocess.SubprocessError):
            found = None
        for f in group:
            f["here"] = None if found is None else f["path"] in found
    return files


def insights(q, user):
    s = Scope(q, user)
    weeks, code, add, dele, where, args, rw, ra, base = s.weeks, s.code, s.add, s.dele, s.where, s.args, s.rw, s.ra, s.base
    today = date.today()
    this_week = sunday(today)

    with connect() as db:
        rows = lambda sql, a=(): [dict(r) for r in db.execute(sql, a)]
        first = db.execute(f"SELECT min(c.day) {base} AND c.day>'1990'", args).fetchone()[0]
        if weeks:
            start = this_week - timedelta(weeks=weeks - 1)
        else:
            start = sunday(date.fromisoformat(first)) if first else this_week
        ranged, rargs = f"{base} AND c.day>=?", [*args, start.isoformat()]

        daily = rows(f"SELECT c.day, count(*) commits, sum({add}) adds, sum({dele}) dels {base} GROUP BY c.day ORDER BY c.day", args)
        n_weeks = max(1, (this_week - start).days // 7 + 1)
        weekly = [{"week": (start + timedelta(weeks=i)).isoformat(), "commits": 0, "adds": 0, "dels": 0}
                  for i in range(n_weeks)]
        prev = {"commits": 0, "adds": 0, "dels": 0}
        prev_start = start - timedelta(weeks=n_weeks)
        for d in daily:
            day = date.fromisoformat(d["day"])
            i = (sunday(day) - start).days // 7
            tgt = weekly[i] if 0 <= i < n_weeks else prev if weeks and prev_start <= day < start else None
            if tgt:
                for k in ("commits", "adds", "dels"):
                    tgt[k] += d[k]

        days = {date.fromisoformat(d["day"]) for d in daily}
        streak, d = 0, today if today in days else today - timedelta(days=1)
        while d in days:
            streak += 1; d -= timedelta(days=1)
        longest = run = 0
        last = None
        for d in sorted(x for x in days if x >= start):
            run = run + 1 if last and (d - last).days == 1 else 1
            longest, last = max(longest, run), d

        repos = {r["id"]: r for r in rows(
            f"""SELECT r.id,r.name,r.owner,r.private,r.archived,r.stars,r.issues,r.prs,r.merged_prs,r.pushed_at,r.status,
                r.disk_kb,(SELECT coalesce(sum(lines),0) FROM snapshot s WHERE s.repo=r.id AND s.code>={int(code)}) lines
                FROM repos r WHERE {' AND '.join(rw)}""", ra)}
        for r in repos.values():
            r.update(commits=0, adds=0, dels=0, spark=[0] * min(n_weeks, 26))
        for r in rows(f"SELECT c.repo, count(*) commits, sum({add}) adds, sum({dele}) dels {ranged} GROUP BY c.repo", rargs):
            repos[r.pop("repo")].update(r)
        n = min(n_weeks, 26)
        spark0 = this_week - timedelta(weeks=n - 1)
        for r in rows(f"SELECT c.repo, c.day, count(*) n {base} AND c.day>=? GROUP BY 1,2", [*args, spark0.isoformat()]):
            i = (date.fromisoformat(r["day"]) - spark0).days // 7
            if i < n:
                repos[r["repo"]]["spark"][i] += r["n"]

        scope = "AND x.code=1" if code else ""
        files = rows(f"""SELECT r.id, r.name repo, r.refs_hash, CASE WHEN r.status!='gone' THEN r.branch END branch,
            x.path, x.lang, count(*) commits, sum(x.adds) adds, sum(x.dels) dels
            FROM changes x JOIN commits c ON c.id=x.commit_id JOIN repos r ON r.id=c.repo
            WHERE {' AND '.join(where)} AND c.day>=? {scope} GROUP BY c.repo, x.path
            ORDER BY commits DESC, adds+dels DESC LIMIT 15""", rargs)
        langs = rows(f"""SELECT x.lang, sum(x.adds) adds, sum(x.dels) dels
            FROM changes x JOIN commits c ON c.id=x.commit_id JOIN repos r ON r.id=c.repo
            WHERE {' AND '.join(where)} AND c.day>=? {scope} GROUP BY x.lang ORDER BY adds DESC""", rargs)
        size = rows(f"""SELECT s.lang, sum(s.lines) lines, sum(s.files) files FROM snapshot s JOIN repos r ON r.id=s.repo
            WHERE {' AND '.join(rw)} AND s.code>={int(code)} GROUP BY s.lang ORDER BY lines DESC""", ra)
        people = rows(f"""SELECT CASE WHEN {s.mine} THEN ? ELSE c.author END name, count(*) commits, sum({add}) adds, sum({dele}) dels, max(c.day) last,
            count(DISTINCT c.repo) repos {ranged} GROUP BY 1 ORDER BY commits DESC LIMIT 15""", [s.login, user["login"], *rargs])
        cols = f"r.name repo, c.sha, c.day, c.author, c.subject, {add} adds, {dele} dels"
        return {
            "attention": attention(db, s, today), "hues": hues(db, user),
            "strata": rows(f"""SELECT date(c.day, '-'||strftime('%w',c.day)||' days') week, c.repo, count(*) commits,
                sum({add}) adds, sum({dele}) dels {ranged} GROUP BY 1,2 ORDER BY 1 DESC, 4 DESC""", rargs),
            "start": start.isoformat(), "weekly": weekly, "prev": prev if weeks else None,
            "calendar": [d for d in daily if d["day"] >= (this_week - timedelta(weeks=52)).isoformat()],
            "today": today.isoformat(), "streak": streak, "longest": longest,
            "active_days": sum(start <= d <= today for d in days),
            "punch": rows(f"SELECT CAST(strftime('%w',c.day) AS INT) dow, c.hour, count(*) n {ranged} GROUP BY 1,2", rargs),
            "repos": list(repos.values()), "files": locate(files), "langs": langs, "size": size, "people": people,
            "largest": rows(f"SELECT {cols} {ranged} ORDER BY {add}+{dele} DESC LIMIT 10", rargs),
            "recent": rows(f"SELECT {cols} {ranged} ORDER BY c.ts DESC LIMIT 15", rargs),
            "traffic": rows(f"""SELECT r.id, r.name repo, sum(t.views) views, sum(t.visitors) visitors, sum(t.clones) clones,
                sum(t.cloners) cloners, min(t.day) since FROM traffic t JOIN repos r ON r.id=t.repo
                WHERE {' AND '.join(rw)} AND t.day>=? GROUP BY r.id ORDER BY views DESC, clones DESC LIMIT 15""",
                [*ra, start.isoformat()]) if user["owner"] else None,  # GitHub shows traffic only to people who can push
        }


def recap(q, user):
    """One month (2026-12) or year (2026) of the person's own work, to show to others."""
    period = q.get("period", [""])[0]
    if not re.fullmatch(r"(19|20)\d\d(-(0[1-9]|1[0-2]))?", period):
        raise ValueError(period)
    s = Scope({}, user)  # their commits, code only, default branches, every repo
    part = "date(c.day, '-'||strftime('%w',c.day)||' days')" if len(period) == 7 else "substr(c.day,1,7)||'-01'"
    base, args = f"{s.base} AND substr(c.day,1,{len(period)})=?", [*s.args, period]
    with connect() as db:
        rows = lambda sql, a=args: [dict(r) for r in db.execute(sql, a)]
        total = rows(f"SELECT count(*) commits, count(DISTINCT c.day) days, coalesce(sum({s.add}),0) adds, coalesce(sum({s.dele}),0) dels {base}")[0]
        return {"period": period, **total,
                "months": [r["m"] for r in rows(f"SELECT DISTINCT substr(c.day,1,7) m {s.base} AND c.day BETWEEN '1990' AND ? ORDER BY 1 DESC",
                                                [*s.args, date.today().isoformat()])],
                "repos": rows(f"SELECT r.id, r.name, r.private, count(*) commits, sum({s.add}) adds {base} GROUP BY r.id ORDER BY adds DESC, commits DESC"),
                "parts": rows(f"SELECT {part} start, c.repo, count(*) commits, sum({s.add}) adds {base} GROUP BY 1,2 ORDER BY 1 DESC"),
                "langs": rows(f"""SELECT x.lang, sum(x.adds) adds FROM changes x JOIN commits c ON c.id=x.commit_id JOIN repos r ON r.id=c.repo
                    WHERE {' AND '.join(s.where)} AND substr(c.day,1,{len(period)})=? AND x.code=1 GROUP BY x.lang HAVING sum(x.adds)>0 ORDER BY adds DESC LIMIT 3""")}


class Handler(BaseHTTPRequestHandler):
    timeout = 30
    server_version, sys_version = "repo-insights", ""

    def send(self, code, body, ctype="application/json", extra=(), cache="no-store", form="'self'"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))),
                     ("Cache-Control", cache), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", f"default-src 'self'; base-uri 'none'; form-action {form}; frame-ancestors 'none'"),
                     *extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def file(self, entry, cache="no-store"):
        with open(os.path.join(os.path.dirname(__file__), "static", entry[0]), "rb") as f:
            self.send(200, f.read(), entry[1], cache=cache)

    def go(self, where, *cookies):
        self.send(303, b"", extra=[("Location", where), *cookies])

    def sign_in(self, code=200, note=""):
        """The sign-in page keeps only the messages that apply."""
        with open(os.path.join(os.path.dirname(__file__), "static", "login.html"), encoding="utf-8") as f:
            page = f.read()
        keep = {note or "welcome", "button" if auth.ready() else "setup"}
        page = re.sub(r"<!--(\w+)-->(.*?)<!--/\1-->", lambda m: m[2] if m[1] in keep else "", page, flags=re.S)
        self.send(code, page.encode(), "text/html; charset=utf-8")

    def refuse(self, path):
        if not auth.is_public(self.headers):
            return self.send(401, {"error": "login required"}, extra=[("WWW-Authenticate", 'Basic realm="Repo Insights"')])
        if path.startswith("/api/"):
            return self.send(401, {"error": "sign in again"})
        self.sign_in()

    def oauth(self, url):
        if url.path == "/auth/login":
            where, c = auth.begin()
            return self.go(where, c)
        try:
            person, c = auth.finish(self.headers, parse_qs(url.query))
            if person:
                visitors.wake.set()
        except Exception as e:  # expired, cancelled or forged sign-in, or GitHub unreachable
            print(f"[auth] sign-in failed: {type(e).__name__}")
            return self.sign_in(400, "failed")
        done = auth.set_cookie(auth.STATE, "", 0)
        return self.go("/", c, done) if person else self.sign_in(403, "denied")

    def new_app(self, url):
        """GitHub sends the owner back here after creating the app."""
        try:
            auth.create_app(parse_qs(url.query))
        except Exception as e:
            print(f"[auth] app setup failed: {type(e).__name__}")
            return self.sign_in(400, "failed")
        self.go("/auth/login")

    def set_up(self):
        where, manifest = auth.manifest()
        with open(os.path.join(os.path.dirname(__file__), "static", "setup.html"), encoding="utf-8") as f:
            page = f.read().replace("{{where}}", html.escape(where)).replace("{{manifest}}", html.escape(manifest))
        self.send(200, page.encode(), "text/html; charset=utf-8", form="https://github.com")

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/healthz":
            return self.send(200, {"ok": True})
        if auth.PUBLIC_URL and auth.is_public(self.headers) and self.headers.get("X-Forwarded-Proto") == "http":
            return self.go(auth.PUBLIC_URL + "/")  # sign-in cookies only work over HTTPS
        if url.path in OPEN:
            return self.file(OPEN[url.path], "no-cache" if url.path == "/style.css" else "max-age=86400")
        if url.path in ("/auth/login", "/auth/callback") and auth.ready() and auth.is_public(self.headers):
            return self.oauth(url)
        if url.path == "/auth/app" and auth.SAFE:
            return self.new_app(url)
        user = auth.who(self.headers)
        if not user:
            return self.refuse(url.path)
        try:
            if url.path in STATIC:
                self.file(STATIC[url.path])
            elif url.path == "/setup" and user["owner"] and auth.SAFE and not guests.app():
                self.set_up()
            elif url.path == "/api/guests" and user["owner"]:
                with connect() as db:
                    self.send(200, guests.listing(db))
            elif url.path == "/api/meta":
                self.send(200, meta(user))
            elif url.path == "/api/insights":
                self.send(200, insights(parse_qs(url.query), user))
            elif url.path == "/api/recap":
                self.send(200, recap(parse_qs(url.query), user))
            elif url.path == "/api/layer":
                self.send(200, largest(parse_qs(url.query), user))
            else:
                self.send(404, {"error": "not found"})
        except (ValueError, OverflowError):
            self.send(400, {"error": "bad request"})

    def edit_guests(self, user):
        try:
            body = json.loads(self.rfile.read(max(0, min(int(self.headers.get("Content-Length") or 0), 1000))))
            if self.path.endswith("add"):
                guests.add(str(body["login"]), user["id"])
            else:
                guests.remove(str(body["id"]))
                visitors.wake.set()
        except (KeyError, TypeError, json.JSONDecodeError):
            return self.send(400, {"error": "Bad request"})
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:
            print(f"[guests] list change failed: {type(e).__name__}")
            return self.send(502, {"error": "GitHub couldn’t be reached. Try again in a minute."})
        with connect() as db:
            self.send(200, guests.listing(db))

    def set_aside(self, user, url):
        """Snooze, ignore or bring back for this person only. Answers with their new list under the filters in the query."""
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 4000:
                raise ValueError
            body, s = json.loads(self.rfile.read(size)), Scope(parse_qs(url.query), user)
            rid, item, days = body["repo"], body["item"], body.get("days")
            add = url.path.endswith("add")
            if type(rid) is not int or abs(rid) >= 2**63 or type(item) is not str or not 0 < len(item) <= 2000 \
                    or add and (type(days) is not int or days not in (0, 7, 30)):
                raise ValueError
            vis, va = visible(user)
            with connect() as db:
                repo = db.execute(f"SELECT name FROM repos r WHERE r.id=? AND {vis}", [rid, *va]).fetchone()
                if not repo:
                    return self.send(404, {"error": "not found"})
                if add:
                    # The title comes from the stored item, so nothing but real items gets in
                    fixed = {"*": (repo["name"], f"https://github.com/{repo['name']}"), "quiet": ("Went quiet", "")}
                    found = fixed.get(item) or next(((t["title"], t["url"]) for t in db.execute(
                        "SELECT kind,title,url FROM todo WHERE repo=?", (rid,)) if item_key(t) == item), None)
                    if not found:
                        return self.send(404, {"error": "not found"})
                    now = int(time.time())
                    db.execute("DELETE FROM aside WHERE person=? AND until!=0 AND until<=?", (user["id"], now))
                    db.execute("INSERT OR REPLACE INTO aside VALUES(?,?,?,?,?,?)",
                               (user["id"], rid, item, now + days * 86400 if days else 0, *found))
                else:
                    db.execute("DELETE FROM aside WHERE person=? AND repo=? AND item=?", (user["id"], rid, item))
                db.commit()
                self.send(200, attention(db, s, date.today()))
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError, RecursionError):
            self.send(400, {"error": "Bad request"})

    def do_POST(self):
        user = auth.who(self.headers)
        if not user:
            return self.refuse("/api/")
        # Custom header: other sites can't send it, so they can't act for the visitor
        if self.headers.get("X-Requested-With") != "panel":
            return self.send(403, {"error": "forbidden"})
        if self.path == "/api/sync" and user["owner"]:
            collector.wake.set()
            return self.send(202, {"ok": True})
        if self.path in ("/api/guests/add", "/api/guests/remove") and user["owner"]:
            return self.edit_guests(user)
        url = urlsplit(self.path)
        if url.path in ("/api/aside/add", "/api/aside/undo"):
            return self.set_aside(user, url)
        if self.path == "/auth/logout":
            return self.send(200, {"ok": True}, extra=[auth.set_cookie(auth.SESSION, "", 0)])
        self.send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        path = urlsplit(self.path).path  # never log the query: it can hold a sign-in code
        if path != "/healthz":
            print(f"{self.command} {path} {args[1] if len(args) > 1 else ''}")


if __name__ == "__main__":
    if not auth.PASSWORD or auth.PASSWORD == "change-me":
        sys.exit("Set PANEL_PASSWORD in .env: this panel shows private repo data")
    threading.Thread(target=collector.loop, daemon=True).start()
    threading.Thread(target=visitors.loop, daemon=True).start()
    ThreadingHTTPServer(("", 8080), Handler).serve_forever()
