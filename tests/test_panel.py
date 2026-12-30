"""Runs the panel against a stand-in GitHub and throwaway repos. Needs git and openssl; touches no network or real data."""
import base64, json, os, re, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

TMP = Path(tempfile.mkdtemp())
os.environ |= {"DATA_DIR": f"{TMP}/data", "GITHUB_TOKEN": "OWNER-TOKEN", "PANEL_USER": "admin", "PANEL_PASSWORD": "pw",
               "PUBLIC_URL": "https://panel.example", "SESSION_SECRET": "s" * 40, "GITHUB_CLIENT_ID": "id", "HOME": str(TMP),
               "GITHUB_CLIENT_SECRET": "CLIENT-SECRET", "EXCLUDE": "", "INCLUDE_FORKS": "0", "MY_EMAILS": "", "IGNORE_PATHS": ""}
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.dont_write_bytecode = True
import auth, collector, guests, server

OWNER, ANN, BOB, EVE = ("me", 1), ("ann", 2), ("bob", 3), ("eve", 4)
calls, shared = [], {}


def sh(*cmd, cwd=None, **env):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True, env=os.environ | env).stdout


def commit(repo, files, who="me", subject="work", when="2026-01-07T12:00:00+0000"):
    path = TMP / "web" / f"{repo}.git"
    if not path.exists():
        path.mkdir(parents=True)
        sh("git", "init", "-q", "-b", "main", cwd=path)
    for name, text in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    sh("git", "add", "-A", cwd=path)
    sh("git", "commit", "-q", "--allow-empty", "-m", subject, cwd=path, GIT_AUTHOR_NAME=who, GIT_AUTHOR_EMAIL=f"{re.sub('[^a-z]', '', who)}@x.io",
       GIT_COMMITTER_NAME="c", GIT_COMMITTER_EMAIL="c@x.io", GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    return path


REPOS = {10: ("me/app", True, [OWNER, ANN]), 11: ("me/public", False, [OWNER]), 20: ("ann/secret", True, [ANN, BOB])}


def node(rid):
    name, private, _ = REPOS[rid]
    return {"databaseId": rid, "nameWithOwner": name, "isPrivate": private, "isFork": False, "isArchived": False, "description": "",
            "stargazerCount": 0, "diskUsage": 1, "pushedAt": "2026-01-07T12:00:00Z", "defaultBranchRef": {"name": "main"},
            "issues": {"totalCount": 0}, "open": {"totalCount": 0}, "merged": {"totalCount": 0}}


class GitHub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, d, code=200):
        body = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, body = urlsplit(self.path).path, self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        key = self.headers.get("Authorization", "").removeprefix("Bearer ")
        calls.append((path, key))
        users = {login: uid for login, uid in (OWNER, ANN, BOB, EVE)}
        if path == "/login/oauth/access_token":
            return self.reply({"access_token": "user-" + parse_qs(body)["code"][0]})
        if path == "/user":
            return self.reply({"login": key[5:], "id": users[key[5:]]})
        if path == "/user/installations":
            return self.reply({"installations": [{"id": 7, "account": {"id": 2, "type": "User"}}] if key == "user-ann" else []})
        if m := re.fullmatch(r"/users/(\w+)", path):
            return self.reply({"login": m[1], "id": users[m[1]], "type": "User"}) if m[1] in users else self.reply({}, 404)
        if path == "/app/installations":
            return self.reply([{"id": i} for i in shared])
        if path.endswith("/access_tokens"):
            return self.reply({"token": "installation-token"})
        if path == "/installation/repositories":
            return self.reply({"repositories": [{"id": r, "node_id": str(r), "full_name": REPOS[r][0], "size": 1, "fork": False,
                                                 "pushed_at": "2026-01-07T12:00:00Z"} for r in shared[7]]})
        if m := re.fullmatch(r"/repos/(\w+/\w+)/collaborators", path):
            return self.reply([{"id": u[1]} for name, _, people in REPOS.values() if name == m[1] for u in people])
        if "/traffic/" in path:
            return self.reply({path.rsplit("/", 1)[1]: []})
        if re.fullmatch(r"/repos/.*/commits", path):
            return self.reply([{"commit": {"author": {"email": "me@x.io"}}}])
        if "/commits/" in path:
            return self.reply({"author": None})
        if path == "/graphql":
            v = json.loads(body)["variables"]
            if "ids" in v:
                return self.reply({"data": {"nodes": [node(int(i)) for i in v["ids"]]}})
            if "o" in v:
                none = {"nodes": []}
                old = {"number": 1, "title": f"{v['n']} pull", "url": f"https://github.com/{v['o']}/{v['n']}/pull/1", "updatedAt": "2026-01-01T00:00:00Z", "author": {"login": "eve"}}
                return self.reply({"data": {"repository": {"pullRequests": {"nodes": [old]}, "issues": none, "refs": none | {"pageInfo": {"hasNextPage": False}}}}})
            return self.reply({"data": {"viewer": {"login": "me", "databaseId": 1, "repositories": {"pageInfo": {"hasNextPage": False}, "nodes": [node(10), node(11)]}}}})
        self.reply({}, 404)

    do_POST = do_GET


def serve(handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{s.server_port}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


opener = urllib.request.build_opener(NoRedirect)
real = urllib.request.urlopen


def session(user, age=300):
    return f"{auth.SESSION}={auth.sign('session', int(time.time()) + age, *user)}"


def call(path, user=None, body=None, public=True, **headers):
    h = {"Cf-Ray": "x"} if public else {}
    if user:
        h["Cookie"] = user if isinstance(user, str) else session(user)
    if body is not None:
        h["X-Requested-With"] = "panel"
    r = urllib.request.Request(PANEL + path, json.dumps(body).encode() if body is not None else None, h | headers)
    try:
        r = opener.open(r)
    except urllib.error.HTTPError as e:
        r = e
    with r:
        text = r.read().decode()
        return r.status, json.loads(text) if text and r.headers["Content-Type"] == "application/json" else text, r.headers


def basic(password):
    return {"Authorization": "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()}


def names(user):
    return [r["name"] for r in call("/api/meta", user)[1]["repos"]]


def listed(*users):
    with collector.connect() as db:
        db.execute("DELETE FROM guests")
        db.executemany("INSERT INTO guests VALUES(?,?,0,0)", [(str(uid), login) for login, uid in users])


def in_guest_thread(work):
    """Guest syncs run on their own thread, where the owner's token is out of reach."""
    failed = []

    def run():
        try:
            work()
        except BaseException as e:
            failed.append(e)
    t = threading.Thread(target=run)
    t.start()
    t.join()
    if failed:
        raise failed[0]


def setUpModule():
    global PANEL
    server.Handler.log_message = lambda *a: None
    commit("me/app", {"a.py": "1\n2\n3\n", "README.md": "hi\n", "package-lock.json": "{}\n" * 50})
    commit("me/app", {"a.py": "1\n2\n"}, when="2026-01-08T12:00:00+0000")
    p = commit("me/app", {"b.py": "1\n"}, who="ann")
    sh("git", "checkout", "-q", "-b", "side", cwd=p)
    commit("me/app", {"c.py": "1\n1\n"})
    sh("git", "checkout", "-q", "main", cwd=p)
    sh("git", "-c", "user.name=c", "-c", "user.email=c@x.io", "merge", "-q", "--no-ff", "-m", "merge", "side", cwd=p)
    commit("me/public", {"x.py": "1\n"})
    commit("ann/secret", {"s.py": "1\n" * 5}, who="ann", subject="hush")
    sh("git", "config", "--global", "--add", "safe.directory", "*")
    fake = serve(GitHub)
    collector.API, collector.WEB, guests.FREE_GB = fake + "/", f"file://{TMP}/web/", 0

    def urlopen(r, *a, **k):
        r.full_url = re.sub(r"^https://(api\.)?github\.com", fake, r.full_url)
        return real(r, *a, **k)
    urllib.request.urlopen = urlopen
    PANEL = serve(server.Handler)
    server.collector.sync()


class Counting(unittest.TestCase):
    def test_lines_match_git(self):
        d = call("/api/insights?weeks=0&who=all&repo=10", OWNER)[1]
        self.assertEqual((sum(w["commits"] for w in d["weekly"]), sum(w["adds"] for w in d["weekly"]), sum(w["dels"] for w in d["weekly"])), (4, 6, 1))
        self.assertEqual(d["repos"][0]["lines"], 5)

    def test_docs_count_only_when_asked(self):
        d = call("/api/insights?weeks=0&who=all&repo=10&scope=all", OWNER)[1]
        self.assertEqual(sum(w["adds"] for w in d["weekly"]), 7)  # never the lock file

    def test_only_my_commits(self):
        d = call("/api/insights?weeks=0&who=me&repo=10", OWNER)[1]
        self.assertEqual(sum(w["commits"] for w in d["weekly"]), 3)

    def test_names_cannot_forge_commits(self):
        commit("me/public", {"y.py": "1\n"}, who="evil\x01" + "a" * 40 + "\x022026-01-01T00:00:00+00:00\x02me\x02me@x.io\x02forged\x03", subject="a\x01b\x02c\x03d")
        server.collector.sync()
        with collector.connect() as db:
            rows = db.execute("SELECT length(sha), subject FROM commits WHERE repo=11").fetchall()
            self.assertEqual(db.execute("SELECT status FROM repos WHERE id=11").fetchone()[0], "ok")
        self.assertEqual(len(rows), 2)
        self.assertNotIn("forged", [r[1] for r in rows])


class SignIn(unittest.TestCase):
    def setUp(self):
        listed(ANN)

    def login(self, who):
        _, _, h = call("/auth/login")
        state = parse_qs(urlsplit(h["Location"]).query)["state"][0]
        return call(f"/auth/callback?code={who}&state={state}", h["Set-Cookie"].split(";")[0])

    def test_password_only_works_locally(self):
        self.assertEqual(call("/api/meta", public=False, **basic("pw"))[0], 200)
        self.assertEqual(call("/api/meta", public=False, **basic("no"))[0], 401)
        self.assertEqual(call("/api/meta", **basic("pw"))[0], 401)
        self.assertEqual(call("/api/meta", public=False, Host="panel.example", **basic("pw"))[0], 401)

    def test_bad_sessions(self):
        good = session(ANN)
        self.assertEqual(call("/api/meta", good)[0], 200)
        for bad in (None, good[:-3] + "abc", session(ANN, -1), f"{auth.SESSION}={auth.sign('state', int(time.time()) + 99, *ANN)}", f"{auth.SESSION}=%%%"):
            self.assertEqual(call("/api/meta", bad)[0], 401)

    def test_guest_list_goes_by_id(self):
        self.assertEqual(call("/api/meta", EVE)[0], 401)
        self.assertEqual(call("/api/meta", ("ann", 99))[0], 401)
        self.assertEqual(call("/api/meta", ("renamed", 2))[0], 200)

    def test_github_sign_in(self):
        self.assertEqual(self.login("ann")[0], 303)
        self.assertEqual(self.login("me")[0], 303)
        server.visitors.wake.clear()
        code, _, h = self.login("eve")
        self.assertEqual((code, h["Set-Cookie"], server.visitors.wake.is_set()), (403, None, False))
        self.assertEqual(call("/auth/callback?code=ann&state=forged")[0], 400)

    def test_app_setup_needs_the_owners_link(self):
        self.assertEqual(call("/auth/app?code=abcdefghijkl&state=forged")[0], 400)
        self.assertEqual(call("/setup", ANN)[0], 404)
        self.assertIn("Create the GitHub App", call("/setup", OWNER)[1])

    def test_owner_manages_the_list(self):
        self.assertEqual(call("/api/guests/add", ANN, {"login": "eve"})[0], 404)
        self.assertEqual(call("/api/guests/add", OWNER, {"login": "nobody"})[0], 400)
        self.assertEqual(call("/api/guests/add", OWNER, {"login": "eve"})[0], 200)
        self.assertEqual(call("/api/meta", EVE)[0], 200)
        call("/api/guests/remove", OWNER, {"id": "4"})
        self.assertEqual(call("/api/meta", EVE)[0], 401)

    def test_other_sites_cannot_post(self):
        self.assertEqual(call("/api/sync", OWNER, {}, **{"X-Requested-With": "other"})[0], 403)
        self.assertEqual(call("/api/sync", ANN, {})[0], 404)


class Visibility(unittest.TestCase):
    def setUp(self):
        listed(ANN, BOB, EVE)

    def test_guests_see_only_their_repos(self):
        self.assertEqual((names(OWNER), names(ANN), names(EVE)), (["me/app", "me/public"], ["me/app"], []))
        for path in ("/api/insights?weeks=0&who=all&repo=10", "/api/layer?weeks=0&who=all&repo=10&start=2026-01-04&last=2026-12-27", "/api/recap?period=2026"):
            self.assertNotIn("me/app", json.dumps(call(path, EVE)[1]), path)
        self.assertIsNone(call("/api/insights?weeks=0", ANN)[1]["traffic"])

    def test_set_aside_is_personal(self):
        todo = lambda u: [r["name"] for r in call("/api/insights?weeks=0", u)[1]["attention"]["repos"]]
        self.assertIn("me/app", todo(ANN))
        self.assertEqual(call("/api/aside/add", EVE, {"repo": 10, "item": "*", "days": 0})[0], 404)
        self.assertEqual(call("/api/aside/add", ANN, {"repo": 10, "item": "*", "days": 0})[0], 200)
        self.assertEqual(("me/app" in todo(ANN), "me/app" in todo(OWNER)), (False, True))
        call("/api/aside/undo", ANN, {"repo": 10, "item": "*"})
        self.assertIn("me/app", todo(ANN))

    def test_bad_input(self):
        for path in ("/api/insights?weeks=x", "/api/insights?repo=" + "9" * 30, "/api/layer?start=x&last=y", "/api/recap?period=2026'"):
            self.assertEqual(call(path, OWNER)[0], 400, path)


class GuestRepos(unittest.TestCase):
    def test_git_gets_no_secrets(self):
        env = json.dumps(collector.git_env())
        for secret in ("OWNER-TOKEN", "CLIENT-SECRET", "s" * 40):
            self.assertNotIn(secret, env)

    def test_life_of_a_shared_repo(self):
        listed(ANN, BOB)
        guests.save_app({"id": 1, "slug": "panel", "client_id": "id", "client_secret": "x", "pem": sh("openssl", "genrsa", "2048")})
        self.addCleanup(lambda: os.remove(f"{guests.APP_DIR}/app.json"))
        self.assertEqual(os.stat(f"{guests.APP_DIR}/key.pem").st_mode & 0o777, 0o600)
        shared[7] = [20]
        SignIn.login(self, "ann")
        calls.clear()
        in_guest_thread(lambda: server.visitors.tick())
        self.assertNotIn("OWNER-TOKEN", [key for _, key in calls])
        self.assertIn("ann/secret", names(ANN))
        self.assertEqual(names(BOB), ["ann/secret"])
        self.assertNotIn("secret", json.dumps([call(p, OWNER)[1] for p in ("/api/meta", "/api/insights?weeks=0&who=all", "/api/insights?weeks=0&who=all&repo=20")]))
        server.collector.sync()
        self.assertEqual(names(BOB), ["ann/secret"])
        shared.clear()
        in_guest_thread(lambda: server.visitors.tick())
        self.assertEqual((names(BOB), os.path.exists(f"{collector.DATA}/git/20.git")), ([], False))
        self.assertEqual(names(OWNER), ["me/app", "me/public"])


if __name__ == "__main__":
    unittest.main()
