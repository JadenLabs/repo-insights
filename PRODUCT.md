# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Primary:** the owner, a developer with many personal and organization repos, most of them small and many private.
- **Secondary:** collaborators on shared repos.

Both use it on phones as well as desktops.

## Product Purpose

Repo Insights shows activity across every GitHub repo the owner can access, including private ones where GitHub limits its own insights. It supports four jobs:

1. **Track output:** weekly lines of code, commits and streaks, and how they trend.
2. **Look back:** the history of one repo or a past period.
3. **Show work:** numbers worth sharing with other people.
4. **Decide what needs attention** (shown first): stale repos, open issues and PRs, files that change constantly.

It succeeds when these questions can be answered from one place and the numbers can be trusted.

## Positioning

It reads the full git history of every repo, private or public, and reports across all of them together. It also keeps GitHub traffic data beyond the 14 days GitHub retains.

## Operating Context

- Runs as a Docker Compose stack on a small home server.
- Opened over the home network or Tailscale with a password, or from the internet through a Cloudflare tunnel with GitHub sign-in.
- Syncs every 6 hours by default, or on demand with "Sync now".

## Capabilities and Constraints

Confirmed functionality:

- Attention list: new pull requests and issues from other people, waiting pull requests, unfinished branches, old issues, bot updates, repos that went quiet. Your own fresh pull requests are listed as in progress but not counted.
- Anyone signed in can snooze an item or a whole repo for a week or a month, or ignore it until they bring it back. This applies only to them. Failed syncs can't be set aside.
- A page per repo with its open work, layers, charts, files, languages, people and commits. Selecting a week or day in a chart lists its commits.
- Recap: a picture or text of one month or year of your own work, made in the browser. Private repo names are hidden unless turned on.
- Lines added and deleted per week, commits per week, daily activity calendar, commits by weekday and hour, streaks.
- Repo table, codebase size by language, most-changed files, largest commits, recent commits, contributors, traffic.
- Filters, remembered between visits except owner and repo: range, owner, repo (type to search; the four tabs always cover all repos), commits by me or everyone, default or all branches, code only or code with docs and config.

Durable constraints:

- **Numbers match git.** Counts must be traceable to commits, and anything left out must be stated.
- **Works well on a phone.** Phone use matters as much as desktop use.
- **Guests see only their repos.** Only GitHub users the owner adds on the Guests tab can sign in, and each sees only repos they own or collaborate on. People add their own repos through a read-only GitHub App, and the owner does not see those in the panel. Traffic is for the owner only.

Current implementation, not confirmed as permanent:

- Python standard library, SQLite and git on the server; plain HTML, CSS and JavaScript with no build step.
- No third-party scripts; repo data is stored only on the server.

Terminology:

- **Lines** exclude merge commits, lock files, vendored folders, and minified or generated files. "Code only" also excludes docs and config.
- **Me** means commits from addresses linked to the signed-in person's GitHub account, plus those in `MY_EMAILS` for the owner.
- **Week** starts on Sunday, as on GitHub.

Undecided:

- **How work is shown to others beyond the recap.** There is no share link or public view.

## Evidence on Hand

- Real data in `data/insights.db` once a sync has run.
- No testimonials, user research or logo exist. Do not invent them.

## Product Principles

1. **Trust before polish.** If a number could mislead, correct it or explain it where it appears.
2. **Phone and desktop are equals.** No job should require the larger screen.
3. **All repos first, then one.** Start from the whole picture and make any single repo one step away.
4. **Compare fairly.** Collaborators will read these numbers, so say what they count and what they don't.
