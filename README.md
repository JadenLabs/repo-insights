# Repo Insights

A self-hosted dashboard for all your GitHub repos, private ones included. It shows which repos need attention, where your work went, and how many lines you write each week.

GitHub limits its own insights on private repos and shows them one repo at a time. Repo Insights reads the full git history of every repo you can access and reports across all of them.

![The Attention page: repos that need a look on the left, weeks of work drawn as layers on the right](docs/screenshot.png)

<details><summary>On a phone</summary>

<img src="docs/screenshot-phone.png" width="390" alt="The Activity page on a phone in dark mode">

</details>

The repos in these pictures are made up.

## What it shows

- **Attention:** new pull requests and issues from other people, stale pull requests, branches that never got a pull request, old issues, bot updates, and busy repos that went quiet. Snooze or ignore anything you don't want to see.
- **Activity:** lines and commits per week, a daily calendar, streaks, and the hours you work. Select a week or day to see its commits.
- **Repos:** every repo compared, plus a page for each one.
- **Code:** codebase size by language and the files that change most.
- **Traffic:** views and clones, kept beyond GitHub's 14 days.
- **Recap:** an image or text summary of a month or year to share. It is made in your browser and uploaded nowhere.

It works on phones, follows your device's light or dark mode, and loads nothing from third parties.

## Install

You need Docker with Compose, and a GitHub login for the panel to read with.

1. Get the code, open its folder, and create the settings file and data folder:

   ```sh
   cp .env.example .env
   chmod 600 .env
   mkdir -p data
   ```

2. In `.env`, set `PANEL_PASSWORD`. The panel won't start with the example password.

3. Choose how the panel reads GitHub:

   - **A token:** create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) with read access to Contents, Metadata, Issues, Pull requests and Administration (only used for traffic), and put it in `GITHUB_TOKEN`. A fine-grained token covers only one owner: you or one organization.
   - **Your GitHub CLI login:** this covers everything your account can reach. Set `GH_CONFIG_DIR` to the full path of your `gh` folder, such as `/home/you/.config/gh`. Its `hosts.yml` must contain the login; if `gh` keeps it in the system keyring instead, use a token. The folder is mounted read-only, but the login itself can usually write to your repos.

4. The container runs as user `1000:1000`. If `id -u` or `id -g` prints something else, set `PUID` and `PGID` in `.env`.

5. Start it:

   ```sh
   docker compose up -d --build
   ```

Open `http://<your-server>:3002` and sign in with `PANEL_USER` and `PANEL_PASSWORD`. The first sync copies every repo, so it can take a while. Results appear as it goes.

Port 3002 uses plain HTTP and is meant for your own network. Don't forward it on your router; to use the panel from elsewhere, follow the next section.

## Open it to the internet (optional)

From the internet, people sign in with GitHub, and the panel password is refused.

1. In `.env`, set `PUBLIC_URL` to your HTTPS address, such as `https://insights.example.com`, and `SESSION_SECRET` to the output of `openssl rand -hex 32`. Run `docker compose up -d`.
2. Point the address at port 3002. The panel is built for a Cloudflare tunnel. Another reverse proxy must use HTTPS and pass on the original `Host` header; **without it, the panel treats visitors as local and asks them for the password.**
3. On your home network, open `http://<your-server>:3002/setup` and press **Create the GitHub App**. GitHub sends the keys straight to the panel.

The GitHub App handles sign-in and lets guests add their own repos, read-only. If you only want sign-in, create an [OAuth app](https://github.com/settings/applications/new) instead, with the callback URL `https://insights.example.com/auth/callback`, and put its ID and secret in `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`.

To replace the GitHub App, delete it on GitHub, delete `data/app/`, and open `/setup` again.

## Guests

Only you and the people you add on the **Guests** tab can sign in. Changes to that list apply at once.

- Guests see a repo only if they added it themselves or GitHub lists them as its collaborator. They don't see traffic and can't start a sync.
- You don't see the repos guests add, unless you can already reach them. Whoever runs the server can still open the files in `data/`, and the panel tells guests so.
- When someone loses access to a repo on GitHub, it disappears for them at the next sync. If a repo's collaborator list can't be read, guests don't see that repo.
- Each guest can add up to 50 repos and 1 GB, most recently pushed first, without forks. A repo can have up to 50,000 commits. Nothing new is added when the server has less than 20 GB free.
- Repos a guest stops sharing are deleted within about an hour, and everything they added is deleted after 30 days without signing in.

## Settings

Settings are in `.env`. Apply changes with `docker compose up -d`.

| Setting | What it does |
|---|---|
| `PANEL_USER`, `PANEL_PASSWORD` | Login on your own network |
| `TZ` | Time zone, such as `Europe/Berlin` |
| `REFRESH_HOURS` | Hours between syncs. Default: 6 |
| `GITHUB_TOKEN` | Token to read GitHub with, instead of the `gh` login |
| `GH_CONFIG_DIR` | Your `gh` folder, if you don't use a token |
| `PUID`, `PGID` | User and group the container runs as. Default: 1000 |
| `EXCLUDE` | Repos not to copy or count, such as `my-org/backup-*` |
| `INCLUDE_FORKS` | `1` counts forks too |
| `IGNORE_PATHS` | Files not to count, such as `me/site/public/lib/*` |
| `MY_EMAILS` | Commit emails that are yours but not linked to your GitHub account |
| `PUBLIC_URL`, `SESSION_SECRET` | Needed for access from the internet |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | OAuth app, if you don't use the GitHub App |

`EXCLUDE`, `IGNORE_PATHS` and `MY_EMAILS` take several values, separated by commas.

## How lines are counted

- Lines are added up per commit. Merge commits are left out.
- Lock files, vendored folders, and minified or generated files are never counted.
- "Code only" also leaves out docs and config files.
- "Me" means commits from emails linked to your GitHub account, plus `MY_EMAILS`.
- A commit that exists in several repos counts once in totals.
- Weeks start on Sunday, as on GitHub.

## Your data

Everything is in `data/`. **Back it up before you delete it.** Repo copies and commit numbers can be fetched again, but these can't:

- traffic older than 14 days
- the guest list, and what people snoozed or ignored
- the GitHub App's keys in `data/app/`, which must stay private

## Security

- Sign-in with GitHub asks for no permissions; it only learns who someone is. Sessions last 14 days. To sign everyone out, change `SESSION_SECRET`.
- Guests are recognized by their permanent GitHub ID, not their username, and what each may see is checked on every request.
- Guests' repos are read with short-lived, read-only tokens, never with yours, and with limits on time, memory and disk.
- The container has a read-only file system and no extra privileges. Only `data/` is writable.

Found a problem? Please report it privately through the repo's **Security** tab instead of opening an issue.

## Development

The server uses only Python's standard library, SQLite and git. The page is plain HTML, CSS and JavaScript with no build step. After changing anything in `app/`, run `docker compose up -d --build`.

Run the tests in the panel's own image. They use a stand-in for GitHub and never touch your data:

```sh
docker compose build
docker run --rm --tmpfs /tmp:exec -u 1000:1000 -v "$PWD:/src:ro" -w /src repo-insights-repo-insights python -m unittest discover -s tests
```

`tests/demo.py` starts a panel with made-up repos; the command is at the top of the file.

| File | Purpose |
|---|---|
| `app/collector.py` | Copies repos and counts commits |
| `app/guests.py` | Guest list and the repos guests add |
| `app/auth.py` | Sign-in |
| `app/server.py` | Web server and API |
| `app/static/` | The page |
| `tests/` | Tests and demo data |

`PRODUCT.md` describes what the panel is for, and `DESIGN.md` how it should look.

## License

[MIT](LICENSE). The typeface is [Public Sans](https://public-sans.digital.gov/), under the SIL Open Font License (`app/static/public-sans.LICENSE.txt`).
