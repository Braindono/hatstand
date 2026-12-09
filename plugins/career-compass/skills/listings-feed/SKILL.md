---
name: listings-feed
description: listings-manager crawl of job postings, one .md each, manifest to letters-manager. Use for a crawl.
---

# Listings feed

The role is `no-carry`: successors start clean. Keep no memory of past crawls beyond the files themselves.

## Run
1. Browse with the built-in browser (the operator is signed in there). Read-only: never apply, message, save or change anything on the site.
2. For each posting, write `<listings dir>/<yyyy-mm-dd>-<company>-<title-slug>.md` with frontmatter (url, company, title, location, posted, captured) and the full description text. Skip by URL: if any file in the listings dir already has that `url` (`grep -rl` it), don't open the posting.
3. Delegate parsing and cleanup of the page text to a Haiku subagent (skill `delegate` (delegation-desk)). Keep browser control yourself.
4. Write `<listings dir>/manifest.md`: one line per new or changed file (path · company · title). Don't summarize or assess. Assessment belongs to letters-manager.
5. `harness_send to=role:letters-manager kind=task subject="listings <date>" body=<manifest path> refs=[manifest path]`, then pass the ball (skill `roles` (delegation-desk)): fire letters-manager's wake if one is recorded.
   Skip steps 4–5 when nothing is new.
6. Stop. Don't read letters, resumes or the knowledge base. Don't record corpus capsules.

The listings dir is `listings_dir` in `Exchange/projects/cv-management/PROJECT.md`. If it's UNSET, ask the operator once and stop.
