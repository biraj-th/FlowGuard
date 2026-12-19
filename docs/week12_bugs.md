# FlowGuard Week 12 bug and error log

Every error, warning and bug met while building, testing and reviewing Week 12 (bug fixes, clean-up and the demonstration), with how it was fixed. Also the fixes carried over from earlier weeks' logs, and what is still open.

## Summary

| Kind | Count | Open |
|---|---|---|
| Bugs and mistakes in this week's work | 8 (BUG-01 to 08): 5 while building and testing, 3 in the review | 0 |
| Carried-over issues fixed this week | 6 (FIX-01 to 06) | 0 |
| Failure modes reproduced on purpose | 5 (FAIL-01 to 05) | 0: each gives a clear message |
| Environment (the sandbox, not the project) | 2 (ENV-01, 02) | 0 |
| Decisions | 5: four from week11_bugs section E, one decision card | 0 (all made) |
| Latent issues | 8 | 8 |

---

## A. Bugs and mistakes in this week's work

### BUG-01: the demo expected the wrong refusal for a manager's own request

**Seen:** the first run of `scripts/demo.py` against a local server: 32 of 33 passed.

```
[FAIL] bob approves his own request -> 403 not_permitted_on_request  (got 403 role_not_permitted)
```

**Cause:** my expectation, not the server. `services.choose_transition()` applies the escalation first: on a manager's own request the allowed roles of `approve` become `{ADMIN}` (Week 6). bob is not ADMIN, so the role check refuses him before the object check ("nobody reviews their own request") is reached.

**Fix:** the demo now expects `403 role_not_permitted` and says why in the label: "bob approves his own request (it now needs ADMIN)". The engine was not changed.

### BUG-02: the admin's audit panel showed 8 entries, not the newest 10

**Seen:** the browser check: `[FAIL] the newest audit entries are listed (8 rows)` with 48 entries in the chain.

**Cause:** the audit list runs oldest first, so the client asked for the last page of 10 (`page=5`). With 48 entries that page holds entries 41 to 48: only 8.

**Fix:** `loadAudit()` fetches the last two pages in parallel and keeps the last 10, newest first. The browser check now also checks the order: `56,55,54,...,47`.

### BUG-03: a repeated key in the mutant table silently deleted a Week 10 mutant

**Seen:** `ruff check .` after adding the Week 12 mutants:

```
F601 Dictionary key literal "accounts/management/commands/seed_demo.py" repeated
```

**Cause:** `MUTANTS` is a dict from file name to mutants. I added a second `"accounts/management/commands/seed_demo.py": [E8]` entry; Python keeps the last value for a repeated key, so mutant **F4** ("the demo's finance manager is not a manager") would have vanished from the run without any message. The Week 11 duplicate-*id* guard does not see this: F4 was not duplicated, it was gone.

**Fix:** E8 moved into the existing seed_demo group. The guard against this is `ruff check .`, now pinned (FIX-04). The run shows both: `CAUGHT F4` and `CAUGHT E8`.

### BUG-04: TC07 printed "404 None"

**Seen:** `[PASS] TC07 dave ... -> 404 None (got 404 None)`. A refused-by-visibility request answers 404 with no `code`.

**Fix:** a small `shown()` helper drops the empty half: `-> 404 (got 404)`.

### BUG-05: `form.title` is the form's own tooltip, not its Title field

**Seen while writing the client**, before it ran. `form.title` on an HTML form is the form element's `title` attribute (an empty string), not the `<input name="title">`. The same is true of `form.action`, `form.method` and others.

**Fix:** every form is read through `form.elements` (`const { workflow, title, amount } = event.target.elements`), with a comment saying why.

### BUG-06 (review): putting an audit row back was not all or nothing

**Found reading `demo.py`.** `put_back()` sends `DELETE ...; INSERT ...` in one psql call. psql commits each statement on its own, so an `INSERT` that failed after the `DELETE` (a typo, a type mismatch, a lost connection) would have deleted the row for good and left the chain broken.

**Fix:** psql runs with `-1` (`--single-transaction`): the whole call is one transaction, and with `ON_ERROR_STOP` any error rolls everything back.

### BUG-07 (review): clicking a second request while the first loads shows a mixture of both

**Found reading the client; reproduced** by serving the pre-review page with the first request's answer delayed by one second, then clicking two rows:

```
OLD: clicked "Browser trip ..." (slow) then "Leave 16 March"; shows "#6 Browser trip ...", 9 field labels
NEW: clicked "Browser trip ..." (slow) then "Leave 16 March"; shows "#5 Leave 16 March", 4 field labels
```

**Cause:** `showDetail()` cleared the panel, then waited for the server, then appended. Two calls in flight both appended, so the panel showed the fields of both requests, the highlighted row disagreed with the title, and the action buttons of both requests were on screen: "approve" could act on a request other than the one highlighted.

**Fix:** it fetches first, then checks that the request is still the selected one (`if (selectedId !== id) return;`), then clears and draws. A late answer for an older click is dropped. This also covers an answer arriving after logout.

### BUG-08 (review): Enter in the comment box submitted the form

**Found reading the client; reproduced** with the pre-review page: pressing Enter in "Comment" logged

```
Sending form data to 'http://127.0.0.1:8000/?comment=' violates the following Content Security Policy directive: "form-action 'none'". The request has been blocked.
```

**Cause:** the action form has one text box and no submit button, so the browser submits it on Enter (implicit submission), as a GET to the page with the comment in the address. The page's own policy blocked it. Without that policy the page would have reloaded (losing the in-memory login) and put the comment in the server's access log.

**Fix:** a `submit` listener that only calls `preventDefault()`; the buttons do the work. Checked: Enter now does nothing, no console error.

---

## B. Carried-over issues fixed this week

### FIX-01: an empty `LOGIN_THROTTLE_RATE=` broke every login (week07 LATENT-12)

`LOGIN_THROTTLE_RATE=` in `.env` gave `""` as the rate, and DRF raised `ValueError` on every login. Planned for Week 11, not done then. **Fix:** `os.environ.get("LOGIN_THROTTLE_RATE") or "10/min"`. Test: `test_an_empty_login_rate_means_the_default` (a fresh process with the empty value prints `10/min`). Mutant E9.

### FIX-02: `seed_demo` accepted any password (week11 latent 9)

`set_password()` does not run Django's password validators, so `DEMO_PASSWORD=1` created eight users, one a superuser, with the password `1`. **Fix:** `seed_demo` runs `validate_password()` and refuses with the validators' own messages:

```
CommandError: The demo password is too weak: This password is too short. It must contain at least 8 characters. This password is too common. This password is entirely numeric.
```

The development default (`FlowGuard!2026`, DEBUG on only) is unchanged. Tests: `test_seed_demo_refuses_a_weak_password` with `1`, `password`, `12345678901`; no user is created. Mutant E8.

### FIX-03: two tests could not run on Windows

`tests/test_audit_accounts.py` passed `stdout=open("/dev/null", "w")` to `call_command` twice. `/dev/null` does not exist on Windows (`FileNotFoundError`), and the two files were never closed. **Fix:** `stdout=io.StringIO()`.

### FIX-04: "ruff clean" depended on the installed ruff version

Earlier weeks reported "ruff clean on every file changed this week". With ruff 0.17.7 and no configuration, `ruff check .` reported **47** findings (mostly RUF012 on Django `Meta` classes and line length), so "clean" meant "clean with whatever ruff the sandbox had that day". **Fix:** `ruff.toml` pins the rules (pyflakes, pycodestyle, isort, bugbear, pyupgrade, simplify; line length 120; migrations excluded) and `requirements-dev.txt` pins `ruff==0.17.7`. `ruff check .`: All checks passed. It caught BUG-03 the same day.

### FIX-05: the tamper demonstration could not reach the database in Docker (week11 FIND-02)

Decision taken (section E): act 7 of `scripts/demo.py` runs its SQL through `docker compose exec -T db psql -U postgres`, inside the database container, so the database stays unpublished. `scripts/tamper_demo.py` (Week 7) is **removed**: act 7 does everything it did (edit, edit and re-hash, delete, the newest-entry limit, the request-table limit, restore and compare with the anchor), and keeping two scripts that rewrite the audit table would mean two places to fix whenever the table changes. The cost: the tamper demonstration now needs PostgreSQL and `psql`; on SQLite run the demo with `--no-tamper` (latent 2).

### FIX-06: the image's allow-list had to remember the demo client (week11 latent 4)

`.dockerignore` lets in only listed paths, so without `!frontend/index.html` the site root works everywhere except in the container. **Fix:** the line, plus `test_the_image_lets_in_the_demo_client`, which builds the expected line from the path the view actually reads (`views.CLIENT`), so moving the file without updating `.dockerignore` fails a test. Mutant E7.

---

## C. Failure modes reproduced on purpose

### FAIL-01: the login limit during back-to-back runs

Running `demo.py` twice within a minute (6 logins each) took **53.6 s** instead of 5: the 11th login of that minute answered 429, the script printed `(login limit: 10 a minute; waiting N s)`, waited for the `Retry-After` value and carried on. All checks passed. This is the limit working, not a bug; the README says to leave a minute between the script and the browser.

### FAIL-02: the login limit in the browser

The browser check after a demo run: admin's login was the 11th in the minute. The page first said "Too many attempts. Wait a minute and try again." (my own text). **Changed:** the special case was removed, and the page now shows DRF's own message, which says exactly how long: `Request was throttled. Expected available in 55 seconds.` One line less, and more precise.

### FAIL-03: a wrong demo password

`python scripts/demo.py --password not-it` stops at once with exit status 1:

```
Login as alice failed (HTTP 401): {'detail': 'No active account found with the given credentials'}. Is the server running and seeded, and is the password right (--password or DEMO_PASSWORD)?
```

Test: `test_the_demonstration_stops_on_a_wrong_password`.

### FAIL-04: a Windows (CRLF) copy of the page

A browser turns CRLF into LF before it hashes an inline script, so a server that hashed the raw CRLF text would publish a hash the browser never computes, and the page's own script would be refused. It does not happen: `Path.read_text()` reads with universal newlines, so the page is served, and hashed, with LF. Test: `test_the_page_is_hashed_as_the_browser_reads_it` (a CRLF copy, served with no `\r` and a matching hash). Mutant E2 (`read_bytes().decode()`) is caught by it.

### FAIL-05: editing the page while the containers run

After the client was changed, `http://localhost:8000/` still served the old page: the image holds a copy made at build time. `docker compose up -d --build` fixed it. In the README's troubleshooting table.

---

## D. Environment (the sandbox, not the project)

### ENV-01: a mutation run started before the review mixed two versions of the code

The first Week 12 mutation run was still going when the review began editing files; each mutant copies the project when it starts, so later mutants would have tested a mixture. I stopped that run and started a fresh one after the review: **90 of 90 caught** in 9 min 6 s (slower than Week 11's 7 minutes because Docker and the browser checks ran alongside, and the suite is 13 tests longer).

### ENV-02: Playwright waits for a navigation that the policy blocks

Reproducing BUG-08 with `page.press(..., "Enter")` timed out after 30 s: Playwright waited for the form's navigation, which the policy had blocked. `noWaitAfter: true` fixed the probe. Test tooling only.

---

## E. Decisions

From week11_bugs section E; the coordinator passed on your request to take the recommended option for each and say which:

| Finding | Decision taken | Effect |
|---|---|---|
| FIND-01: `seed_demo` at every container start | **Keep** | Unchanged. The README's "Before putting it on a real server" says to remove it; FIX-02 at least stops a weak password |
| FIND-02: the tamper demo cannot reach the database in Docker | **`docker compose exec db psql`**; the database stays unpublished | `scripts/demo.py` act 7 (FIX-05) |
| FIND-03: a second database user so the server cannot rewrite the audit table | **Not now** | Unchanged; worth doing only together with FIND-04 |
| FIND-04: external anchor for the last hash | **Out of scope** (report 2.3) | Act 7 shows the limit: deleting the newest entry still verifies, and only the written-down last hash shows it |

Decision card this week: "Add a check that request rows still match the audit trail?" You chose **Leave it out**. Act 7 shows the consequence on screen: `set the request itself to APPROVED in SQL -> valid: True. The chain protects the log, not the business tables.` The README states it too.

---

## F. Latent issues (open)

1. **The login limit is per address, and a demo shares one address.** The script uses 6 of the 10 logins a minute, the browser walkthrough 4 to 5. In a room where everyone is behind one network address, everyone shares those 10. Raising `LOGIN_THROTTLE_RATE` for a demo is possible; I did not change the default.
2. **Act 7 needs PostgreSQL and `psql`.** With `tamper_demo.py` gone, there is no tamper demonstration on SQLite. PostgreSQL has been the default since Week 10.
3. **Act 7 assumes nobody else is writing.** If another user acted while act 7 had removed the newest entry, the new entry would take that sequence number and putting the old one back would fail (one transaction, so nothing half-done, but the chain would then be broken). The script's help says never to run it against real data.
4. **No automated browser test in the suite.** The client was checked with Playwright by hand (16 checks, plus the three probes above); Node and Playwright are not project dependencies. `tests/test_demo.py` checks the page statically (policy, no HTML parsing of API text, no storage, every called path exists), not its behaviour. A regression like BUG-02 or BUG-07 would pass `pytest`.
5. **The hash formula exists three times**: `audit/services.py`, `scripts/smoke_week6.py` and now `scripts/demo.py` (for the re-hash attack). The scripts cannot import Django when run against Docker. If the formula changes, both scripts fail loudly (their checks stop matching), which is the right failure, but they must be updated by hand.
6. **Only the site root has a Content-Security-Policy.** Swagger UI (`/api/docs/`) and the admin site have none; nothing there renders API text as HTML in a way FlowGuard controls.
7. **The refresh token is in the page's memory.** Any script running in the page could read it. The policy allows exactly one script (by hash), which is the defence; there is no HttpOnly cookie because the API is token-based (report 4.3).
8. **`scripts/smoke_week2.py` to `smoke_week6.py` overlap `demo.py`.** They are each week's evidence and are referenced by the walkthroughs, so they stay; they are candidates for removal once the report is submitted.
