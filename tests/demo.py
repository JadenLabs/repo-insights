r"""Fills DATA_DIR with made-up repos, for screenshots and for trying the panel without GitHub:

    docker compose run --rm -e DATA_DIR=/tmp/demo -e PANEL_PASSWORD=demo -e GITHUB_TOKEN=none -v "$PWD/tests:/tests:ro" -p 3003:8080 repo-insights \
        sh -c "PYTHONPATH=/app python /tests/demo.py && python server.py"

Then open port 3003 and sign in with your PANEL_USER and the password demo.
"""
import os, random, time
from datetime import date, datetime, timedelta

os.makedirs(os.environ["DATA_DIR"], exist_ok=True)
import collector

rnd, today = random.Random(7), date.today()
REPOS = [("sam/recipe-box", 1, "TypeScript", 9, 0), ("sam/trail-map", 0, "TypeScript", 6, 30), ("sam/dotfiles", 0, "Shell", 1, 5),
         ("sam/weather-cli", 0, "Rust", 4, 60), ("garden-club/website", 1, "Python", 5, 14), ("garden-club/seed-bot", 1, "Python", 3, 90), ("sam/chess-notes", 0, "Go", 2, 170)]
EXT = {"TypeScript": "ts", "Shell": "sh", "Rust": "rs", "Python": "py", "Go": "go"}
VERBS = ["Add", "Fix", "Speed up", "Simplify", "Test", "Rework"]
THINGS = ["search", "the settings page", "photo uploads", "offline mode", "date handling", "the map view", "error messages", "import and export", "sharing", "the login form"]
collector.Collector()
with collector.connect() as db:
    db.executemany("INSERT OR REPLACE INTO kv VALUES(?,?)", [("login", "sam"), ("owner_id", "1"), ("synced_at", str(int(time.time()))), ("setup", collector.SETUP)])
    db.executemany("INSERT OR IGNORE INTO identity VALUES(?,?)", [("sam", "sam@example.com")])
    for rid, (name, private, lang, pace, quiet) in enumerate(REPOS, 1):
        total, last = 0, today - timedelta(days=quiet)
        for week in range(52):
            burst = rnd.choice([0, 0, 1, 1, 2, 4]) * pace
            for _ in range(burst):
                day = last - timedelta(weeks=week, days=rnd.randrange(7))
                who = ("Sam", "sam@example.com") if rnd.random() < .8 else ("Robin", "robin@example.com")
                hour, adds = min(23, max(0, int(rnd.gauss(16, 4)))), int(rnd.lognormvariate(3.4, 1.2))
                dels, sha = int(adds * rnd.random() * .6), f"{rnd.getrandbits(160):040x}"
                total += adds - dels
                c = db.execute("""INSERT INTO commits(repo,sha,ts,day,hour,author,email,subject,on_default,code_add,code_del,all_add,all_del)
                                  VALUES(?,?,?,?,?,?,?,?,1,?,?,?,?)""", (rid, sha, int(datetime(day.year, day.month, day.day, hour).timestamp()), day.isoformat(), hour,
                               *who, f"{rnd.choice(VERBS)} {rnd.choice(THINGS)}", adds, dels, adds, dels)).lastrowid
                db.execute("INSERT INTO changes VALUES(?,?,?,1,?,?)", (c, f"src/{rnd.choice(['main', 'search', 'store', 'view', 'export'])}.{EXT[lang]}", lang, adds, dels))
        db.execute("INSERT INTO snapshot VALUES(?,?,1,?,?)", (rid, lang, 12, total))
        db.execute("""INSERT INTO repos(id,name,owner,private,fork,archived,stars,issues,prs,merged_prs,disk_kb,pushed_at,branch,status)
                      VALUES(?,?,?,?,0,0,?,?,?,?,100,?,'main','ok')""", (rid, name, name.split("/")[0], private, rnd.randrange(30), rnd.randrange(5), rnd.randrange(3), rnd.randrange(40), last.isoformat() + "T12:00:00Z"))
        db.execute("INSERT INTO traffic VALUES(?,?,?,?,?,?)", (rid, (today - timedelta(days=3)).isoformat(), rnd.randrange(80), 9, rnd.randrange(20), 4))
    todo = [(5, "pr", "#41 Show opening hours on the home page", "robin", 2, 0), (1, "pr", "#18 Let people scale a recipe", "robin", 23, 0), (1, "branch", "meal-planner", None, 40, 12),
            (2, "branch", "elevation-profile", None, 55, 7), (4, "issue", "#9 Wrong wind direction near the poles", "kim", 75, 0), (6, "pr", "#12 Bump requests to 2.33", "dependabot", 30, 0), (3, "pr", "#4 Try a new prompt", "sam", 3, 0)]
    for rid, kind, title, who, days, n in todo:
        db.execute("INSERT INTO todo VALUES(?,?,?,?,?,?,?)", (rid, kind, title, f"https://github.com/{REPOS[rid - 1][0]}#{title.split()[0].strip('#')}", who, (today - timedelta(days=days)).isoformat(), n))
