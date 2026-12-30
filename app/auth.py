"""Who is asking: GitHub sign-in from the internet, a password on the home network."""
import base64, hashlib, hmac, json, os, re, secrets, time
import urllib.parse, urllib.request
from http.cookies import CookieError, SimpleCookie

import guests
from collector import connect

env = lambda k: os.environ.get(k, "").strip()
PASSWORD = env("PANEL_PASSWORD")
LOCAL_USER = env("PANEL_USER") or "admin"
PUBLIC_URL = env("PUBLIC_URL").rstrip("/")
PUBLIC_HOST = urllib.parse.urlsplit(PUBLIC_URL).netloc.lower()
SECRET = env("SESSION_SECRET").encode()
SAFE = bool(PUBLIC_HOST and len(SECRET) >= 32)
SESSION, STATE = "__Host-session", "__Host-state"
DAYS = 14


def client():
    """(id, secret) for sign-in: the GitHub App's once it exists, before that the OAuth app from .env."""
    app = guests.app()
    return (app["client_id"], app["client_secret"]) if app else (env("GITHUB_CLIENT_ID"), env("GITHUB_CLIENT_SECRET"))


def ready():
    return SAFE and all(client())


def is_public(headers):
    """Cloudflare always adds these headers, so a request through the tunnel can't pass as a local one."""
    return bool(headers.get("Cf-Ray") or headers.get("Cf-Connecting-Ip")
                or headers.get("Host", "").lower() == PUBLIC_HOST != "")


def sign(kind, *parts):
    body = "|".join([kind, *map(str, parts)])
    mac = hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{body}|{mac}".encode()).decode().rstrip("=")


def unsign(kind, value):
    try:
        body, mac = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode().rsplit("|", 1)
    except ValueError:
        return None
    good = hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()
    parts = body.split("|")
    if not hmac.compare_digest(mac.encode(), good.encode()) or parts[0] != kind or int(parts[1]) < time.time():
        return None
    return parts[2:]


def cookie(headers, name):
    try:
        c = SimpleCookie(headers.get("Cookie", "")).get(name)
    except CookieError:
        return ""
    return c.value if c else ""


def set_cookie(name, value, age):
    return ("Set-Cookie", f"{name}={value}; Path=/; Max-Age={age}; HttpOnly; Secure; SameSite=Lax")


def owner():
    with connect() as db:
        kv = dict(db.execute("SELECT k,v FROM kv WHERE k IN ('login','owner_id')").fetchall())
    return kv.get("login", ""), kv.get("owner_id", "")


def person(login, uid):
    """The signed-in person, or None when they are not (or no longer) on the guest list. Goes by id: usernames can change hands."""
    own_login, own_id = owner()
    if own_id and str(uid) == own_id:
        return {"login": own_login, "id": own_id, "owner": True}
    with connect() as db:
        listed = db.execute("SELECT 1 FROM guests WHERE id=?", (str(uid),)).fetchone()
    return {"login": login, "id": str(uid), "owner": False} if listed else None


def who(headers):
    if is_public(headers):
        got = unsign("session", cookie(headers, SESSION)) if SAFE else None
        return person(*got) if got else None
    want = base64.b64encode(f"{LOCAL_USER}:{PASSWORD}".encode())
    if hmac.compare_digest(want, headers.get("Authorization", "").removeprefix("Basic ").encode()):
        login, uid = owner()
        return {"login": login, "id": uid, "owner": True, "local": True}
    return None


def begin():
    state = secrets.token_urlsafe(24)
    q = urllib.parse.urlencode({"client_id": client()[0], "redirect_uri": f"{PUBLIC_URL}/auth/callback",
                                "state": state, "allow_signup": "false"})  # no scope: identity only
    return f"https://github.com/login/oauth/authorize?{q}", set_cookie(STATE, sign("state", int(time.time()) + 600, state), 600)


def finish(headers, query):
    """(person, cookie) after GitHub sends the visitor back. person is None when they are not on the list."""
    saved = unsign("state", cookie(headers, STATE))
    state, code = query.get("state", [""])[0], query.get("code", [""])[0]
    if not saved or not code or not hmac.compare_digest(saved[0].encode(), state.encode()):
        raise PermissionError("state")
    cid, secret = client()
    body = urllib.parse.urlencode({"client_id": cid, "client_secret": secret, "code": code,
                                   "redirect_uri": f"{PUBLIC_URL}/auth/callback"}).encode()
    req = urllib.request.Request("https://github.com/login/oauth/access_token", body,
                                 {"Accept": "application/json", "User-Agent": "repo-insights"})
    with urllib.request.urlopen(req, timeout=20) as r:
        token = json.load(r).get("access_token")
    if not token:
        raise PermissionError("code")
    req = urllib.request.Request("https://api.github.com/user", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "repo-insights"})
    with urllib.request.urlopen(req, timeout=20) as r:
        u = json.load(r)
    p = person(u["login"], u["id"])
    with connect() as db:
        db.execute("UPDATE guests SET login=?, seen=? WHERE id=?", (u["login"], int(time.time()), str(u["id"])))
    if p and guests.app():
        found, page = [], 1
        while page <= 5:
            req = urllib.request.Request(f"https://api.github.com/user/installations?per_page=100&page={page}", headers={
                "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "repo-insights"})
            with urllib.request.urlopen(req, timeout=20) as r:
                got = json.load(r)["installations"]
            found += got
            if len(got) < 100:
                break
            page += 1
        with connect() as db:
            guests.link(db, str(u["id"]), found)  # the person's token is not kept
    age = DAYS * 86400
    return p, set_cookie(SESSION, sign("session", int(time.time()) + age, u["login"], u["id"]), age) if p else None


def manifest():
    """(form address, manifest) that creates the GitHub App in one click."""
    state = sign("app", int(time.time()) + 3600, secrets.token_urlsafe(16))
    return f"https://github.com/settings/apps/new?state={urllib.parse.quote(state)}", json.dumps({
        "name": f"Repo Insights {owner()[0]}"[:34], "url": PUBLIC_URL, "public": True,
        "description": "Shows which of your repos need attention and where the work went. Read-only.",
        "hook_attributes": {"url": f"{PUBLIC_URL}/hook", "active": False},
        "redirect_url": f"{PUBLIC_URL}/auth/app", "callback_urls": [f"{PUBLIC_URL}/auth/callback"],
        "setup_url": f"{PUBLIC_URL}/auth/login", "setup_on_update": True,
        "default_permissions": guests.READ, "default_events": []})


def create_app(query):
    code = query.get("code", [""])[0]
    if guests.app() or not unsign("app", query.get("state", [""])[0]) or not re.fullmatch(r"[\w-]{10,100}", code):
        raise PermissionError("state")
    req = urllib.request.Request(f"https://api.github.com/app-manifests/{code}/conversions", b"", {
        "Accept": "application/vnd.github+json", "User-Agent": "repo-insights"})
    with urllib.request.urlopen(req, timeout=20) as r:
        guests.save_app(json.load(r))
