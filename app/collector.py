"""Mirrors repos with git and turns their history into rows in SQLite."""
import fnmatch, hashlib, json, os, re, secrets, sqlite3, subprocess, tempfile, threading, time, traceback
import urllib.error, urllib.parse, urllib.request
from datetime import datetime

DATA = os.environ.get("DATA_DIR", "/data")
DB = f"{DATA}/insights.db"
API, WEB = "https://api.github.com/", "https://github.com/"
EXCLUDE = [p.strip() for p in os.environ.get("EXCLUDE", "").split(",") if p.strip()]
MY_EMAILS = [e.strip().lower() for e in os.environ.get("MY_EMAILS", "").split(",") if e.strip()]
IGNORE_PATHS = [p.strip().lower() for p in os.environ.get("IGNORE_PATHS", "").split(",") if p.strip()]
INCLUDE_FORKS = os.environ.get("INCLUDE_FORKS", "0") == "1"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

SCHEMA = """
CREATE TABLE IF NOT EXISTS repos(id INTEGER PRIMARY KEY, name TEXT, owner TEXT, private INT, fork INT,
  archived INT, description TEXT, stars INT, issues INT, prs INT, merged_prs INT, disk_kb INT,
  pushed_at TEXT, branch TEXT, refs_hash TEXT DEFAULT '', status TEXT DEFAULT 'pending', error TEXT DEFAULT '',
  inst INT DEFAULT 0, checked INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS commits(id INTEGER PRIMARY KEY, repo INT, sha TEXT, ts INT, day TEXT, hour INT,
  author TEXT, email TEXT, subject TEXT, on_default INT DEFAULT 0, dup INT DEFAULT 0,
  code_add INT, code_del INT, all_add INT, all_del INT, UNIQUE(repo, sha));
CREATE INDEX IF NOT EXISTS commits_day ON commits(day);
CREATE INDEX IF NOT EXISTS commits_sha ON commits(sha);
CREATE TABLE IF NOT EXISTS changes(commit_id INT, path TEXT, lang TEXT, code INT, adds INT, dels INT);
CREATE INDEX IF NOT EXISTS changes_commit ON changes(commit_id);
CREATE TABLE IF NOT EXISTS snapshot(repo INT, lang TEXT, code INT, files INT, lines INT, PRIMARY KEY(repo, lang));
CREATE TABLE IF NOT EXISTS traffic(repo INT, day TEXT, views INT DEFAULT 0, visitors INT DEFAULT 0,
  clones INT DEFAULT 0, cloners INT DEFAULT 0, PRIMARY KEY(repo, day));
CREATE TABLE IF NOT EXISTS identity(login TEXT, email TEXT, PRIMARY KEY(login, email));
DROP TABLE IF EXISTS access;
CREATE TABLE IF NOT EXISTS viewers(repo INT, person TEXT, PRIMARY KEY(repo, person));
CREATE TABLE IF NOT EXISTS guests(id TEXT PRIMARY KEY, login TEXT, added INT, seen INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS people(id TEXT PRIMARY KEY, seen INT);
CREATE TABLE IF NOT EXISTS installs(id INTEGER PRIMARY KEY, account TEXT, kind TEXT, synced INT DEFAULT 0, skipped INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS links(person TEXT, inst INT, PRIMARY KEY(person, inst));
CREATE TABLE IF NOT EXISTS todo(repo INT, kind TEXT, title TEXT, url TEXT, author TEXT, updated TEXT, n INT);
CREATE TABLE IF NOT EXISTS aside(person TEXT, repo INT, item TEXT, until INT, title TEXT, url TEXT, PRIMARY KEY(person, repo, item));
DROP TABLE IF EXISTS me;
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""

CODE = {
    "Python": "py pyw pyi", "JavaScript": "js jsx mjs cjs", "TypeScript": "ts tsx mts cts", "Java": "java",
    "Kotlin": "kt kts", "C": "c h", "C++": "cpp cc cxx hpp hh ino", "C#": "cs", "Go": "go", "Rust": "rs",
    "HTML": "html htm", "CSS": "css scss sass less", "Vue": "vue", "Svelte": "svelte", "Astro": "astro",
    "PHP": "php", "Ruby": "rb", "Swift": "swift", "Shell": "sh bash zsh fish", "PowerShell": "ps1 bat cmd",
    "SQL": "sql", "Lua": "lua", "GDScript": "gd", "Shaders": "glsl vsh fsh frag vert hlsl gdshader wgsl",
    "MATLAB": "m", "R": "r", "Dart": "dart", "Assembly": "asm s", "Groovy": "groovy gradle",
    "mcfunction": "mcfunction", "Skript": "sk", "Haskell": "hs", "Prisma": "prisma", "GraphQL": "graphql gql",
    "Jinja": "jinja j2 ejs hbs",
}
OTHER = {"Markdown": "md mdx rst", "JSON": "json jsonc json5", "YAML": "yml yaml", "TOML": "toml",
         "TeX": "tex", "Config": "ini cfg conf properties", "XML": "xml"}
EXT = {e: (lang, 1) for lang, es in CODE.items() for e in es.split()}
EXT |= {e: (lang, 0) for lang, es in OTHER.items() for e in es.split()}
FILES = {"dockerfile": ("Docker", 1), "makefile": ("Makefile", 1)}
# Generated, vendored or locked files: nobody wrote these lines by hand
SKIP = re.compile(
    r"(^|/)(node_modules|bower_components|vendor|third_party|site-packages|\.?venv|env/lib|dist|build|out|target"
    r"|\.next|\.nuxt|\.svelte-kit|\.gradle|\.idea|\.vs|__pycache__|coverage|\.yarn|obj|bin|\.astro|\.obsidian|\.claude/skills)/"
    r"|(^|/)(package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|composer\.lock|gradlew(\.bat)?|next-env\.d\.ts|lunr\.js|jquery[^/]*\.js)$"
    r"|\.min\.(js|css)$|\.bundle\.js$|\.(map|lock)$|[._-]generated\.", re.I)


RULES = hashlib.sha1(repr((SKIP.pattern, EXT, FILES, IGNORE_PATHS)).encode()).hexdigest()

# Settings that change what a sync stores; editing one of them triggers a sync at the next start
SETUP = hashlib.sha1(repr(("collaborators", RULES, EXCLUDE, MY_EMAILS, INCLUDE_FORKS)).encode()).hexdigest()


def classify(repo, path):
    """(language, is_code), or None when the file should not count."""
    if SKIP.search(path) or any(fnmatch.fnmatch(f"{repo}/{path}".lower(), p) for p in IGNORE_PATHS):
        return None
    base = path.rsplit("/", 1)[-1].lower()
    return FILES.get(base) or (EXT.get(base.rsplit(".", 1)[1]) if "." in base else None)


def connect():
    db = sqlite3.connect(DB, timeout=60)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    return db


class TooBig(Exception):
    """A guest's repo is over a limit."""


cred = threading.local()  # .get is set in the guest thread, which must never use the owner's token


def token():
    if hasattr(cred, "get"):
        return cred.get()
    if t := os.environ.get("GITHUB_TOKEN", "").strip():
        return t
    try:
        m = re.search(r"oauth_token:\s*(\S+)", open("/gh/hosts.yml").read())
    except OSError:
        m = None
    if not m:
        raise RuntimeError("No GitHub token: set GITHUB_TOKEN in .env, or run `gh auth login` on the host")
    return m[1]


def api(path, body=None):
    req = urllib.request.Request(
        API + path, data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {token()}", "Accept": "application/vnd.github+json",
                 "User-Agent": "repo-insights"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def git_env(**extra):
    """Git reads files other people wrote, so it gets none of the panel's settings or secrets."""
    return {k: os.environ[k] for k in ("PATH", "HOME", "TZ", "LANG") if k in os.environ} | {"GIT_TERMINAL_PROMPT": "0"} | extra


def git(*args, cwd=None, stdin=None, timeout=3600):
    guest = hasattr(cred, "get")
    # The token goes through the environment, so it never lands in argv or .git/config
    helper = '!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f'
    env = git_env(GH_TOKEN=token()) if args[0] == "fetch" else git_env()
    cmd = ["nice", "-n", "15", "git", "-c", "credential.helper=", "-c", f"credential.https://github.com.helper={helper}",
         "-c", "core.bigFileThreshold=2m", "-c", "core.quotePath=false", "-c", "diff.renameLimit=400",
         "-c", "gc.auto=0", *args]
    if guest:
        return guest_git(cmd, args[0] == "fetch", cwd, env, stdin)
    p = subprocess.run(cmd, cwd=cwd, env=env, input=stdin, capture_output=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"git {args[0]}: {p.stderr.decode(errors='replace').strip()[-300:]}")
    return p.stdout.decode(errors="replace")


GUEST_MB = 1024  # disk one guest may use


def guest_git(cmd, fetch, cwd, env, stdin):
    """Strangers choose these repos, so memory, time, disk and output are all capped."""
    i = cmd.index("git") + 1
    cmd = [*cmd[:i], "-c", "core.packedGitLimit=256m", "-c", "core.packedGitWindowSize=32m", "-c", "pack.threads=1", *cmd[i:]]
    blocks = (GUEST_MB if fetch else 64) * 2048
    limited = ["sh", "-c", f'ulimit -v 2500000; ulimit -f {blocks}; exec "$@"', "sh", *cmd]
    with tempfile.TemporaryFile(dir=DATA) as out, tempfile.TemporaryFile(dir=DATA) as err:
        try:
            p = subprocess.run(limited, cwd=cwd, env=env, input=stdin, stdout=out, stderr=err, timeout=900 if fetch else 300)
        except subprocess.TimeoutExpired:
            raise TooBig("took too long") from None
        out.seek(0); err.seek(0)
        if p.returncode:
            raise RuntimeError(f"git: {err.read(2000).decode(errors='replace').strip()[-300:] or p.returncode}")
        return out.read().decode(errors="replace")


def numstat(blob):
    """Yield (path, adds, dels) from `--numstat -z` output; binary files are skipped."""
    parts = iter(blob.lstrip("\n\0").split("\0"))
    for part in parts:
        f = part.lstrip("\n").split("\t", 2)
        if len(f) != 3:
            continue
        path = f[2]
        if not path:  # rename: "adds dels <empty>", then old path, then new path
            next(parts, None)
            path = next(parts, "")
        if f[0] != "-":
            yield path, int(f[0]), int(f[1])


TODO_Q = """query($o:String!,$n:String!,$after:String){repository(owner:$o,name:$n){
 pullRequests(states:OPEN,first:50,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number title url updatedAt author{login}}}
 issues(states:OPEN,first:50,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number title url updatedAt author{login}}}
 refs(refPrefix:"refs/heads/",first:100,after:$after){pageInfo{hasNextPage endCursor}
 nodes{name associatedPullRequests(first:1){totalCount}}}}}"""
BOT_BRANCH = re.compile(r"^(dependabot|renovate|gh-pages|changeset-release)(/|$)")

REPO_FIELDS = """databaseId nameWithOwner isPrivate isFork isArchived description
 stargazerCount diskUsage pushedAt defaultBranchRef{name} issues(states:OPEN){totalCount}
 open:pullRequests(states:OPEN){totalCount} merged:pullRequests(states:MERGED){totalCount}"""
REPOS_Q = """query($after:String){viewer{login databaseId repositories(first:50,after:$after,
 affiliations:[OWNER,COLLABORATOR,ORGANIZATION_MEMBER],ownerAffiliations:[OWNER,COLLABORATOR,ORGANIZATION_MEMBER]){
 pageInfo{hasNextPage endCursor} nodes{%s}}}}""" % REPO_FIELDS


class Collector:
    def __init__(self):
        self.wake = threading.Event()
        self.state = {"running": False, "done": 0, "total": 0, "current": "", "error": ""}
        os.makedirs(f"{DATA}/git", exist_ok=True)
        with connect() as db:
            db.executescript(SCHEMA)
            have = {r["name"] for r in db.execute("PRAGMA table_info(repos)")}
            for col in {"inst", "checked"} - have:
                db.execute(f"ALTER TABLE repos ADD COLUMN {col} INT DEFAULT 0")
            old = db.execute("SELECT v FROM kv WHERE k='rules'").fetchone()
            if not old or old[0] != RULES:  # counting rules changed: recount from the local clones
                for sql in ("DELETE FROM changes", "DELETE FROM commits", "UPDATE repos SET refs_hash='', checked=0"):
                    db.execute(sql)
                db.execute("INSERT OR REPLACE INTO kv VALUES('rules',?)", (RULES,))

    def loop(self):
        hours = float(os.environ.get("REFRESH_HOURS") or 6)
        with connect() as db:
            kv = dict(db.execute("SELECT k,v FROM kv").fetchall())
        if kv.get("setup") == SETUP:  # a restart alone is no reason to fetch everything again
            self.wake.wait(max(0, int(kv.get("synced_at", 0)) + hours * 3600 - time.time()))
        while True:
            self.wake.clear()
            try:
                self.state.update(running=True, error="", done=0, total=0)
                self.sync()
            except Exception as e:
                traceback.print_exc()
                self.state["error"] = str(e)[:300]
            self.state.update(running=False, current="")
            self.wake.wait(hours * 3600)

    @staticmethod
    def upsert(db, n, inst):
        """inst is the GitHub App installation a guest's repo is read through, or 0 for the owner's token."""
        db.execute(
            """INSERT INTO repos(id,name,owner,private,fork,archived,description,stars,issues,prs,merged_prs,
               disk_kb,pushed_at,branch,inst) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET name=excluded.name,owner=excluded.owner,private=excluded.private,
               archived=excluded.archived,description=excluded.description,stars=excluded.stars,
               issues=excluded.issues,prs=excluded.prs,merged_prs=excluded.merged_prs,disk_kb=excluded.disk_kb,
               pushed_at=excluded.pushed_at,branch=excluded.branch,
               inst=CASE WHEN excluded.inst!=0 AND repos.inst=0 AND repos.status!='gone' THEN 0 ELSE excluded.inst END""",
            (n["databaseId"], n["nameWithOwner"], n["nameWithOwner"].split("/")[0], n["isPrivate"], n["isFork"],
             n["isArchived"], n["description"], n["stargazerCount"], n["issues"]["totalCount"],
             n["open"]["totalCount"], n["merged"]["totalCount"], n["diskUsage"], n["pushedAt"],
             (n["defaultBranchRef"] or {}).get("name"), inst))

    def sync(self):
        db = connect()
        after, nodes = None, []
        while True:
            res = api("graphql", {"query": REPOS_Q, "variables": {"after": after}})
            if not res.get("data"):
                raise RuntimeError(f"GitHub GraphQL: {res.get('errors')}")
            v = res["data"]["viewer"]
            nodes += [n for n in v["repositories"]["nodes"] if n]
            if not v["repositories"]["pageInfo"]["hasNextPage"]:
                break
            after = v["repositories"]["pageInfo"]["endCursor"]
        login = v["login"]
        db.executemany("INSERT OR REPLACE INTO kv VALUES(?,?)", [("login", login), ("owner_id", str(v["databaseId"]))])
        for e in (f"{login}@users.noreply.github.com", f"{v['databaseId']}+{login}@users.noreply.github.com", *MY_EMAILS):
            db.execute("INSERT OR IGNORE INTO identity VALUES(?,?)", (login.lower(), e.lower()))
        for n in nodes:
            self.upsert(db, n, 0)
        ids = [n["databaseId"] for n in nodes]
        marks = ",".join("?" * len(ids))
        for sql in (f"UPDATE repos SET status='gone' WHERE inst=0 AND id NOT IN ({marks})",
                    f"DELETE FROM viewers WHERE repo NOT IN ({marks}) AND repo NOT IN (SELECT id FROM repos WHERE inst!=0)", f"DELETE FROM todo WHERE repo NOT IN ({marks}) AND repo NOT IN (SELECT id FROM repos WHERE inst!=0)"):
            db.execute(sql, ids)
        db.commit()
        nodes.sort(key=lambda n: n["diskUsage"] or 0)  # small ones first, so the panel fills quickly
        self.state["total"] = len(nodes)
        for i, n in enumerate(nodes):
            rid, name = n["databaseId"], n["nameWithOwner"]
            self.state.update(done=i, current=name)
            status, error = "ok", ""
            try:
                self.sync_access(db, rid, name)
                if n["isFork"] and not INCLUDE_FORKS:
                    status = "fork"
                elif any(fnmatch.fnmatch(name.lower(), p.lower()) for p in EXCLUDE):
                    status = "excluded"
                elif not n["defaultBranchRef"]:
                    status = "empty"
                else:
                    self.sync_repo(db, rid, name, n["defaultBranchRef"]["name"], login)
                self.sync_todo(db, rid, n)
                self.sync_traffic(db, rid, name)
            except Exception as e:
                db.rollback()
                status, error = "error", str(e)[:300]
                print(f"[sync] {name}: {error}")
            db.execute("UPDATE repos SET status=?, error=? WHERE id=?", (status, error, rid))
            db.commit()
        # The same commit can live in several repos (copies, transfers): count it once in totals
        db.execute("UPDATE commits SET dup=0 WHERE dup=1")
        db.execute("""UPDATE commits SET dup=1 WHERE id IN (SELECT id FROM (SELECT id, row_number() OVER
                      (PARTITION BY sha ORDER BY on_default DESC, id) n FROM commits WHERE repo IN (SELECT id FROM repos WHERE inst=0
                      OR id IN (SELECT repo FROM viewers WHERE person=?))) WHERE n>1)""", (str(v["databaseId"]),))
        db.executemany("INSERT OR REPLACE INTO kv VALUES(?,?)", [("synced_at", str(int(time.time()))), ("setup", SETUP)])
        db.commit()
        db.close()
        self.state["done"] = len(nodes)
        print(f"[sync] finished {len(nodes)} repos")

    def sync_repo(self, db, rid, name, branch, login):
        """login is the owner's, or None for a guest's repo."""
        guest = login is None
        label = f"guest repo {rid}" if guest else name  # guests' repo names stay out of the log
        path = f"{DATA}/git/{rid}.git"
        if not os.path.exists(f"{path}/HEAD"):
            git("init", "-q", "--bare", path)
        git("fetch", "-q", "--prune", "--no-tags", "--force", f"{WEB}{name}.git",
            "+refs/heads/*:refs/heads/*", cwd=path)
        refs = git("for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", cwd=path)
        digest = hashlib.sha1(f"{branch}\n{refs}".encode()).hexdigest()
        if digest == db.execute("SELECT refs_hash FROM repos WHERE id=?", (rid,)).fetchone()[0]:
            return
        head = f"refs/heads/{branch}"
        every = git("rev-list", "--no-merges", "--branches", cwd=path).split()
        if guest and len(every) > 50000:
            raise TooBig("more than 50,000 commits")
        default = set(git("rev-list", "--no-merges", head, cwd=path).split())
        known = {r[0] for r in db.execute("SELECT sha FROM commits WHERE repo=?", (rid,))}
        gone = known - set(every)
        for sha in gone:  # rewritten history
            db.execute("DELETE FROM changes WHERE commit_id=(SELECT id FROM commits WHERE repo=? AND sha=?)", (rid, sha))
            db.execute("DELETE FROM commits WHERE repo=? AND sha=?", (rid, sha))
        db.commit()  # short transactions: the owner's and the guests' syncs share the database
        new = [s for s in every if s not in known]
        mark = secrets.token_hex(12)  # unguessable, so no author name or subject can pass for a separator
        for i in range(0, len(new), 500):
            log = git("log", "--no-walk=unsorted", "--stdin", "--root", "-M", "--numstat", "-z",
                      f"--format={mark}1%H{mark}2%aI{mark}2%an{mark}2%ae{mark}2%s{mark}3", cwd=path,
                      stdin="\n".join(new[i:i + 500]).encode())
            for chunk in log.split(mark + "1")[1:]:
                self.store(db, rid, name, chunk, mark)
            db.commit()
            if guest and db.execute("""SELECT count(*) FROM changes WHERE commit_id IN
                                       (SELECT id FROM commits WHERE repo=?)""", (rid,)).fetchone()[0] > 500000:
                raise TooBig("more than 500,000 file changes")
        # Exact line counts of the default branch as it is today
        langs = {}
        for p, adds, _ in numstat(git("diff", "--numstat", "-z", "--no-renames", EMPTY_TREE, head, cwd=path)):
            if c := classify(name, p):
                t = langs.setdefault(c, [0, 0])
                t[0] += 1
                t[1] += adds
        db.execute("UPDATE commits SET on_default=0 WHERE repo=?", (rid,))
        db.executemany("UPDATE commits SET on_default=1 WHERE repo=? AND sha=?", [(rid, s) for s in default])
        db.execute("DELETE FROM snapshot WHERE repo=?", (rid,))
        db.executemany("INSERT INTO snapshot VALUES(?,?,?,?,?)",
                       [(rid, lang, code, f, n) for (lang, code), (f, n) in langs.items()])
        # Which addresses belong to whom? GitHub knows which commits belong to each login
        db.commit()
        for user in () if guest else (login.lower(),):
            try:
                for c in api(f"repos/{name}/commits?author={user}&per_page=100"):
                    db.execute("INSERT OR IGNORE INTO identity VALUES(?,?)", (user, c["commit"]["author"]["email"].lower()))
            except urllib.error.HTTPError as e:
                print(f"[sync] {name}: author lookup HTTP {e.code}")
        self.sync_authors(db, rid, name)
        db.execute("UPDATE repos SET refs_hash=? WHERE id=?", (digest, rid))
        print(f"[sync] {label}: {len(new)} new, {len(gone)} removed")

    @staticmethod
    def sync_authors(db, rid, name):
        """Guests can filter by "me" too, so ask GitHub whose each unknown address is: one commit per address settles it."""
        for email, sha in db.execute("""SELECT email, max(sha) FROM commits WHERE repo=? AND email NOT IN
                                        (SELECT email FROM identity) GROUP BY email LIMIT 200""", (rid,)).fetchall():
            try:
                author = api(f"repos/{name}/commits/{sha}?per_page=1").get("author")
            except urllib.error.HTTPError as e:
                print(f"[sync] repo {rid}: author lookup HTTP {e.code}")
                continue
            if author and author.get("login"):
                db.execute("INSERT OR IGNORE INTO identity VALUES(?,?)", (author["login"].lower(), email))
                db.commit()

    @staticmethod
    def sync_access(db, rid, name, always=None):
        """Who may see this repo, by account id: usernames can change hands. On any doubt nobody but the owner does."""
        people, page = [], 1
        try:
            while True:
                got = [str(c["id"]) for c in api(f"repos/{name}/collaborators?per_page=100&page={page}")]
                people += got
                if len(got) < 100:
                    break
                page += 1
        except Exception as e:
            people = []
            print(f"[sync] repo {rid}: hidden from guests, collaborator list failed ({e})")
        if always:
            people.append(always)
        db.execute("DELETE FROM viewers WHERE repo=?", (rid,))
        db.executemany("INSERT OR IGNORE INTO viewers VALUES(?,?)", [(rid, u) for u in people])
        db.commit()

    @staticmethod
    def sync_todo(db, rid, n):
        """Open pull requests, open issues, and branches with work that never got a pull request."""
        rows = []
        if n["defaultBranchRef"] and not n["isFork"] and not n["isArchived"]:
            owner, repo = n["nameWithOwner"].split("/")
            after, lone, first = None, [], True
            while True:
                res = api("graphql", {"query": TODO_Q, "variables": {"o": owner, "n": repo, "after": after}})
                if not (res.get("data") or {}).get("repository"):
                    raise RuntimeError(f"GitHub GraphQL: {res.get('errors')}")
                d = res["data"]["repository"]
                if first:
                    for kind, key in (("pr", "pullRequests"), ("issue", "issues")):
                        rows += [(rid, kind, f"#{t['number']} {t['title']}", t["url"], (t["author"] or {}).get("login"),
                                  t["updatedAt"][:10], 0) for t in d[key]["nodes"]]
                    first = False
                lone += [b["name"] for b in d["refs"]["nodes"] if not b["associatedPullRequests"]["totalCount"]]
                if not d["refs"]["pageInfo"]["hasNextPage"]:
                    break
                after = d["refs"]["pageInfo"]["endCursor"]
            path, main = f"{DATA}/git/{rid}.git", n["defaultBranchRef"]["name"]
            for b in lone[:100] if hasattr(cred, "get") else lone:
                if b == main or BOT_BRANCH.match(b) or not os.path.exists(f"{path}/HEAD"):
                    continue
                # --cherry-pick drops commits already on the default branch under another hash
                try:
                    ahead = int(git("rev-list", "--count", "--cherry-pick", "--right-only", "--no-merges",
                                    f"refs/heads/{main}...refs/heads/{b}", cwd=path))
                except RuntimeError:  # branch appeared after the fetch
                    continue
                if ahead:
                    when = git("log", "-1", "--format=%cs", f"refs/heads/{b}", cwd=path).strip()
                    url = f"https://github.com/{owner}/{repo}/tree/{urllib.parse.quote(b)}"
                    rows.append((rid, "branch", b, url, None, when, ahead))
        db.execute("DELETE FROM todo WHERE repo=?", (rid,))
        db.executemany("INSERT INTO todo VALUES(?,?,?,?,?,?,?)", rows)

    @staticmethod
    def store(db, rid, name, chunk, mark):
        head, _, stat = chunk.partition(mark + "3")
        sha, iso, author, email, subject = head.split(mark + "2", 4)
        when = datetime.fromisoformat(iso)  # keeps the author's own UTC offset
        rows, code, total = [], [0, 0], [0, 0]
        for path, a, d in numstat(stat):
            if c := classify(name, path):
                rows.append((path, c[0], c[1], a, d))
                total[0] += a; total[1] += d
                if c[1]:
                    code[0] += a; code[1] += d
        cur = db.execute(
            """INSERT INTO commits(repo,sha,ts,day,hour,author,email,subject,code_add,code_del,all_add,all_del)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rid, sha, int(when.timestamp()), when.date().isoformat(), when.hour, author, email.lower(),
             subject[:200], *code, *total))
        db.executemany("INSERT INTO changes VALUES(?,?,?,?,?,?)", [(cur.lastrowid, *r) for r in rows])

    @staticmethod
    def sync_traffic(db, rid, name):
        """GitHub only keeps 14 days of traffic; saving it here builds a longer history."""
        for kind, a, b in (("views", "views", "visitors"), ("clones", "clones", "cloners")):
            try:
                res = api(f"repos/{name}/traffic/{kind}")
            except urllib.error.HTTPError as e:
                if e.code in (403, 404):  # needs push access
                    return
                raise
            for t in res[kind]:
                if t["count"]:
                    db.execute(f"""INSERT INTO traffic(repo,day,{a},{b}) VALUES(?,?,?,?)
                                   ON CONFLICT(repo,day) DO UPDATE SET {a}=excluded.{a},{b}=excluded.{b}""",
                               (rid, t["timestamp"][:10], t["count"], t["uniques"]))
