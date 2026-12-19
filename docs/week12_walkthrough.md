# FlowGuard Week 12 walkthrough: bug fixes, clean-up and the demonstration

This explains every file and command added or changed in Week 12, in the final (reviewed) version, so you can study it and check it yourself. Week 12 is Day 11 in the SDLC report's plan (5.3): **"Bug fixes, clean-up and demonstration script"**, done when **"the full demonstration runs in five minutes without errors."**

Commands are shown for a Linux or macOS shell. On Windows use PowerShell; `python` and `docker compose` commands are the same.

---

## 1. Result

| | |
|---|---|
| Done when | The full demonstration runs in five minutes without errors |
| Met? | **Yes.** From a no-cache image build and an empty database: image built in 14 s, site root answering 8 s later, `python scripts/demo.py` **36 of 36 checks passed in 4.2 s**; 29 s end to end. With the layer cache: 13 s to the site root, demo 6.0 s. Then the demo client in a real browser (headless Chromium): **16 of 16** checks, no console errors and no blocked content. The five minutes are for a person presenting; the machine part takes under a minute. |
| Demonstration | `scripts/demo.py`, seven acts covering TC01 to TC15 and TC17, including tampering with the audit table directly in PostgreSQL (TC13, TC14) and putting it back exactly |
| Demo client | `frontend/index.html` at the site root (report 5.2 and 7): log in, create, submit, approve with a comment, filter, page through, and as admin verify the chain |
| Bug fixes | 6 carried over (empty login rate, weak demo password, Windows-only test failure, unpinned lint rules, tamper demo unreachable in Docker, the image's allow-list), 8 found this week; all fixed. See `week12_bugs.md` |
| Clean-up | `scripts/tamper_demo.py` removed (act 7 does all of it); lint rules pinned; the subprocess helper shared by the tests |
| Tests | **348 passed on PostgreSQL** (335 in Week 11, +13); **343 passed, 5 skipped on SQLite**; branch coverage 97% (PostgreSQL), 96% (SQLite); `ruff check .` clean |
| Mutation check | **90 of 90** caught (81 old, of which K7 retargeted, and 9 new, E1 to E9) |
| Code lines in this week's files | 1,096 at the start, 1,676 after the build, **1,671 after the review** (section 7) |

---

## 2. The big picture

```
python scripts/demo.py                         browser: http://localhost:8000/
   |  acts 1-6: HTTP, as alice, bob, dave,        |  GET /  -> frontend/index.html
   |  grace, admin (6 logins)                     |     + Content-Security-Policy (config/views.py)
   v                                              v
+------------------------------- web (gunicorn, Django) -------------------------------+
|   /api/...  the same API as Week 11; nothing in the engine changed this week                |
+----------------------------------------------------------------------------------------+
   |
   |  act 7 only: docker compose exec -T db psql -U postgres -d flowguard
   v  (SQL straight into the database, as an attacker with database access would)
+------------------------------- db (PostgreSQL 16) -----------------------------------+
```

Week 12 adds two ways to *show* the system, and no new API. Both talk to the API exactly as any client would: the demo client shows whatever `available_transitions` the server offers, and the script checks status codes and states the server returns. Only act 7 goes around the API, on purpose.

---

## 3. File by file

### 3.1 `frontend/index.html` (new): the demo client

One file: HTML, an inline `<style>` and an inline `<script>`. No framework, no build step, no file from another site (report 5.1 asks for a single-page client; nothing needs installing).

**Layout.** A header (who is logged in, Log out), a status line, then two views:

- *Log in*: username and password.
- *The app*: "New request" (workflow, title, amount), "Requests you can see" (filters for state and workflow, the table, Previous/Next), the detail panel on the right (fields, action buttons with an optional comment, history), and "Audit trail (ADMIN)" at the bottom for admins only.

**How it talks to the API.** Everything goes through one function:

```js
async function api(method, path, body, retry = true) {
  const headers = { "Content-Type": "application/json" };
  if (session.access) headers.Authorization = `Bearer ${session.access}`;
  const response = await fetch(`/api/${path}`, { method, headers, body: body && JSON.stringify(body) });
  if (response.status === 401 && retry && session.refresh) { ... refresh once, then retry once ... }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, data);
  return data;
}
```

- **Tokens live in a JavaScript object** (`session`), never in `localStorage`, `sessionStorage` or a cookie. Reloading the page logs you out. That is deliberate: storage outlives the page and is readable by any script that ever runs on this address.
- **An expired access token (15 minutes) is refreshed once** with the refresh token; if that fails too, the page logs out with "Your session has expired."
- **Errors become one line.** `describe()` turns DRF's shapes (`{"detail": ...}`, `{"field": ["..."]}`) into text for the status line. A 429 shows DRF's own message: "Request was throttled. Expected available in 55 seconds."

**Text from the API is never parsed as HTML.** Every value is written with `textContent` (helpers `cell()` and `stateBadge()`). A request titled `<b>bold</b>` shows those characters; it does not turn bold. The browser check creates exactly such a title to prove it.

**The page decides nothing.** The action buttons are the request's `available_transitions`, as computed by the server for this user. The amount box appears only for workflows whose conditions read `amount` (it looks at the workflow's transitions, not at the name "Expense"). The audit section is hidden for non-admins, but that is cosmetic: the API answers 403 to them anyway.

**Three details worth knowing** (each was a bug this week, see `week12_bugs.md`):

- Forms are read through `form.elements`, because `form.title` is the form's own tooltip, not the Title field (BUG-05).
- `showDetail(id)` fetches first, then draws only `if (selectedId === id)`: a slow answer for a row clicked earlier is dropped instead of being mixed into the panel (BUG-07).
- The action form ignores `submit`, so Enter in the comment box does nothing (BUG-08). The audit panel reads the last *two* pages so it always has the newest 10 (BUG-02).

### 3.2 `config/views.py` (new): serving the page with a strict policy

```python
@require_safe
def demo_client(request):
    html = CLIENT.read_text(encoding="utf-8")
    script, style = (re.search(rf"<{tag}>(.*?)</{tag}>", html, re.DOTALL)[1] for tag in ("script", "style"))
    response = HttpResponse(html)
    response["Content-Security-Policy"] = (
        f"default-src 'none'; script-src {_hash(script)}; style-src {_hash(style)}; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return response
```

- **Content-Security-Policy (CSP)** is a header that tells the browser what this page may load and run. `default-src 'none'` forbids everything; each following directive allows one thing back.
- **`script-src 'sha256-...'`** allows exactly one script: the one whose SHA-256 matches. If someone managed to inject `<script>` into the page, its hash would not match and the browser would refuse it. Inline event handlers (`onclick="..."`) and `style="..."` attributes are refused too, which is why the page has none.
- The hashes are **computed from the file at each request**, so editing the page can never leave a stale hash. Reading ~15 KB and hashing it costs microseconds.
- `read_text()` uses universal newlines, so a Windows copy with CRLF endings is served and hashed with LF, which is how the browser hashes it (FAIL-04 in the bug log).
- `connect-src 'self'`: `fetch()` may only reach this server. `form-action 'none'`: no form may submit anywhere (the page uses `fetch`). `frame-ancestors 'none'`: no other site may show this page in a frame (clickjacking).
- `@require_safe`: GET and HEAD only; POST and PUT answer 405.

### 3.3 `config/urls.py` (changed)

The Week 11 redirect (`/` to `/api/docs/`) is replaced by `path("", demo_client, name="demo-client")`. Swagger UI is one click away, linked in the page's header.

### 3.4 `.dockerignore` (changed)

One line: `!frontend/index.html`. The file denies everything by default (Week 11); without this line the container would answer 500 at the site root while every test passed. `test_the_image_lets_in_the_demo_client` now ties the line to the path the view reads.

### 3.5 `scripts/demo.py` (new): the demonstration

Run it with the server up: `python scripts/demo.py`. It needs only Python 3's standard library (`urllib`, `subprocess`), because it runs on your computer, outside the container. If `python-dotenv` is installed it reads `DEMO_PASSWORD` and `POSTGRES_DB` from `.env` without changing its own environment (`dotenv_values`, not `load_dotenv`).

Options: `--base-url` (default `http://127.0.0.1:8000`), `--password`, `--psql` (how to reach the database), `--no-tamper` (skip act 7), `--pause` (wait for Enter between acts, for presenting).

**The seven acts** (each line printed is one check, PASS or FAIL):

| Act | What it shows | Report |
|---|---|---|
| 1 | alice logs in (tokens), a wrong password is 401, no token is 401; bob's team and roles | FR1, TC01 to TC03 |
| 2 | alice's leave request: she submits; she cannot approve it (403 `role_not_permitted`); dave, Sales manager, cannot even see it (404); bob is offered exactly approve and reject, approves; approving again is 400 `invalid_transition` | FR4 to FR6, TC04 to TC08 |
| 3 | bob's own request: bob is refused (it now needs ADMIN), admin approves | Week 6 escalation |
| 4 | 30,000 is approved by bob alone; 85,000 goes on to `PENDING_FINANCE`, bob cannot approve that step, grace (FINANCE) does; the history lists alice, bob, grace | FR7, FR12, TC09, TC10, use case 3.4 |
| 5 | alice's list holds only her requests; dave's holds none of Engineering's; `?status=APPROVED` filters | FR11, TC15 |
| 6 | one transition adds exactly one audit entry; the chain verifies; PATCH, PUT and DELETE on an entry are 405; alice cannot read the trail | FR8 to FR10, TC11, TC12, TC17 |
| 7 | tampering in the database (below) | TC13, TC14, report 4.4 |

**The pieces.**

- `call()` sends one request and returns `(status, JSON)`. On 429 it waits for `Retry-After` and retries once; on 401 with a user it logs in again once (only matters with `--pause` over 15 minutes).
- `step(label, user, request, transition, wanted)` performs one transition and checks the outcome: `wanted` is `(200, "PENDING")` or `(403, "role_not_permitted")`, the HTTP status and either the new state or the refusal's `code`.
- `every()` follows `next` through a paginated list.

**Act 7, step by step.** The target is entry *k*: alice's `request.created` for "Leave 16 March", made in act 6, with one entry after it. The script first writes down the anchor (the last hash, as `verify` reports it).

1. **Edit**: `UPDATE audit_auditentry SET payload = ...` changes the title. Verify: **broken at #k, `hash_mismatch`** (TC13).
2. **Edit and re-hash**: the same edit, plus a new `hash` computed with the published formula (`entry_hash()`, a copy of `audit.services.entry_hash`). Entry *k* is now self-consistent, but entry *k+1* still carries the old hash as its `prev_hash`: **broken at #k+1, `prev_hash_mismatch`**.
3. **Delete** entry *k*: **broken at #k+1, `sequence_gap`** (TC14).
4. Two things the chain cannot see, printed as `[INFO]`, not as checks: deleting the **newest** entry still verifies (only the written-down anchor shows it, report 4.4); changing the **request's own state** in its table still verifies (the chain protects the log, not the business tables; the reconciliation check was left out by your decision).
5. **Every row is put back** and the last check compares: valid, and the same last hash as the anchor.

How it touches the database safely:

```python
def sql(self, statement, **values):
    command = [*self.psql, "-v", "ON_ERROR_STOP=1", "-1qtA", *(f"-v{k}={v}" for k, v in values.items()), "-f-"]
    result = subprocess.run(command, input=statement, ...)
```

- `self.psql` is by default `docker compose exec -T db psql -U postgres -d flowguard`: psql *inside* the database container, as the superuser, over the container's own socket. That is why the database never has to be published. `-T` gives psql plain input and output instead of a terminal.
- Values (a saved row as JSON, a forged payload) are passed as **psql variables** (`-v row=...`) and used as `:'row'` in the SQL, so psql quotes them. Nothing read from the database is pasted into SQL text.
- `-1` runs each call as one transaction: a restore that fails halfway changes nothing (BUG-06).
- A row is saved with `row_to_json(t)` and restored with `DELETE ...; INSERT INTO audit_auditentry SELECT * FROM json_populate_record(NULL::audit_auditentry, :'row')`: every column, exactly as it was, including the primary key and timestamp.
- Each attack runs in `try ... finally: put_back(...)`, so a failed check or a crash still restores the row.

### 3.6 `scripts/tamper_demo.py` (removed)

The Week 7 script did the same tampering through Django's own database connection and refused to run with DEBUG off, so it could not run against Docker (week11 FIND-02). Act 7 now covers all its checks. Two scripts rewriting the audit table would be two places to fix on every table change. Its loss: no tamper demonstration on SQLite (use `--no-tamper`). The Week 7 and Week 10 walkthroughs still describe it as it was then.

### 3.7 `accounts/management/commands/seed_demo.py` (changed)

`_resolve_password()` now runs Django's password validators on the demo password (the development default is unchanged). `DEMO_PASSWORD=1` stops with: `The demo password is too weak: This password is too short. ... This password is too common. This password is entirely numeric.` This matters because one of the eight users is a superuser.

### 3.8 `config/settings.py` (changed)

```python
"login": os.environ.get("LOGIN_THROTTLE_RATE") or "10/min",
```

`or` instead of a default argument: an *empty* value (`LOGIN_THROTTLE_RATE=` in `.env`) now means the default, instead of breaking every login with a `ValueError` (week07 LATENT-12).

### 3.9 `ruff.toml` (new) and `requirements-dev.txt` (changed)

`ruff.toml` fixes which lint rules apply (E, F, W, I, B, UP, SIM; line length 120; migrations excluded), and `requirements-dev.txt` pins `ruff==0.17.7`. Before this, "ruff clean" depended on whichever ruff was installed; with this week's version and no configuration it reported 47 findings. Run `ruff check .`.

### 3.10 `scripts/mutation_check.py` (changed)

K7 ("the site root is a 404") now removes the demo client's URL instead of the old redirect. Nine new mutants, E1 to E9:

| Id | Breaks | Caught by |
|---|---|---|
| E1 | the policy allows any inline script (`'unsafe-inline'`) | the site-root policy test |
| E2 | the page is read as raw bytes (CRLF kept) | the CRLF test |
| E3 | the site root accepts POST | the read-only test |
| E4 | `connect-src *` | the site-root policy test |
| E5 | one `textContent` becomes `innerHTML` | the no-HTML-parsing test |
| E6 | the refresh token goes to `localStorage` | the same test (no storage) |
| E7 | `.dockerignore` drops the page | the image allow-list test |
| E8 | `seed_demo` skips the password rules | the weak-password test |
| E9 | an empty login rate breaks login | the empty-rate test |

### 3.11 Tests

- **`tests/test_demo.py` (new, 9 tests).** The site root: 200, HTML, a policy whose hashes match the served script and style, `default-src 'none'`, `connect-src 'self'`, `frame-ancestors 'none'`; a CRLF copy is served and hashed with LF; HEAD works, POST and PUT are 405; the page source has no `innerHTML`/`eval`/`document.write`/`new Function`, no inline handlers or styles, no other site, no storage; **every API path the page calls resolves** (so renaming an endpoint breaks a test, not the demo). Then `scripts/demo.py` itself, run as a separate process against a live test server seeded with `seed_demo`: every check must pass (act 7 included when the tests run on PostgreSQL and `psql` is installed, against the test database), and a wrong password must stop it with exit status 1.
- **`tests/conftest.py`**: `run_python()` and `STRONG_KEY` moved here from `test_deployment.py`, so `test_accounts.py` and `test_demo.py` start subprocesses the same way.
- **`tests/test_accounts.py` (+4)**: weak demo passwords refused (3 cases); an empty login rate means `10/min`.
- **`tests/test_deployment.py`**: the redirect test removed (the root is the client now); the allow-list test added.
- **`tests/test_audit_accounts.py`**: `io.StringIO()` instead of `/dev/null` (Windows).

### 3.12 `README.md` and `.env.example` (changed)

The README gained "The demonstration (five minutes)", the site root in the quick start and API table, `ruff check .`, the test count, a note that the chain does not protect the business tables, and five troubleshooting rows (throttle, wrong demo password, psql not reachable, the page not changing until rebuilt). `.env.example` says the demo password must pass Django's rules.

---

## 4. Running the demonstration yourself

```sh
docker compose up -d --build            # wait for the site root, about 10 seconds
python scripts/demo.py                   # 36 checks; exit status 0
# wait one minute (10 logins a minute per address; the script used 6)
# open http://localhost:8000/ and repeat a step by hand
```

What you should see (excerpt from this week's run against Docker):

```
== Act 2: a leave request, and who may act on it (FR4-FR6, TC04-TC08) ==
[PASS] alice creates 'Leave 2-3 March' -> 201 DRAFT  (HTTP 201)
[PASS] TC04 alice submits her draft -> 200 PENDING  (got 200 PENDING)
[PASS] TC05 alice approves her own request -> 403 role_not_permitted  (got 403 role_not_permitted)
[PASS] TC07 dave, Sales manager, approves Engineering's request -> 404  (got 404)
...
== Act 7: tampering with the database directly (TC13, TC14) ==
[INFO] target: entry #39, alice's request.created for 'Leave 16 March'; anchor written down: last hash 97899e634682ddab... of #40
[PASS] TC13 edit entry #39's title in SQL -> reported at #39, hash_mismatch  (Entry #39 no longer matches its hash.)
[PASS] edit #39 AND re-hash it with the published formula -> reported at #40, prev_hash_mismatch  (Entry #40 does not point at entry #39.)
[PASS] TC14 delete entry #39 in SQL -> reported at #40, sequence_gap  (Expected entry #39, found #40.)
[INFO] what the chain cannot see (report 4.4):
[INFO]   delete the NEWEST entry #40 -> valid: True. Only the anchor shows it: last hash now 87bdec1f941672b2...
[INFO]   set the request itself to APPROVED in SQL -> valid: True. The chain protects the log, not the business tables.
[PASS] every row put back: valid, same last hash as the anchor

36 of 36 checks passed in 6.0 s.
```

Run it twice in a row and the second run pauses about 50 seconds at a login (the limit); it then passes. Without Docker: `PGPASSWORD=... python scripts/demo.py --psql "psql -h localhost -U flowguard -d flowguard"` against `runserver`, or `--no-tamper`.

A screenshot of the client after the browser check (admin's view, an 85,000 claim approved by bob and grace, the chain verified) is in the project files: `screenshots/week12_demo_client.png`.

---

## 5. Commands run this week

### Baseline

```
git log -1 --oneline           63c8d60 Day 10: Docker Compose packaging and README
python -m pytest               335 passed (PostgreSQL)
ruff check . (no config)       47 findings  -> ruff.toml (FIX-04)
```

### Build, then the first test runs

```
python scripts/demo.py --base-url http://127.0.0.1:8010 --psql "psql -h localhost -U flowguard -d flowguard_demo"
                               32 of 33 (BUG-01), then 33 of 33; a second run 53.6 s (FAIL-01)
python -m pytest tests/test_demo.py     1 failed: my "no href" rule caught the page's own link to /api/docs/;
                                        the rule now forbids other sites and javascript: only
ruff check .                   F601 repeated key (BUG-03)
python -m pytest               348 passed (PostgreSQL), 343 passed + 5 skipped (SQLite)
```

### Docker and the browser

```
docker compose up -d --build   site root 200 after 12 s
python scripts/demo.py         33 of 33 in 5.0 s (default --psql: docker compose exec db psql)
node client_e2e.js             stopped at admin's login: the 11th login that minute (FAIL-02)
node client_e2e.js             14 of 16: BUG-02 (8 audit rows), and a console line for the deliberate
                               wrong password (expected; the check now ignores only that)
node client_e2e.js             stopped again: the container still served the old page (FAIL-05)
docker compose up -d --build   then: 16 of 16
```

The browser check (Playwright, run by hand; not part of the repository) logs in as alice, bob, grace and admin; creates an 85,000 claim titled with HTML tags; submits, approves as manager and as finance; filters on `PENDING_FINANCE`; verifies the chain; checks the 10 newest entries are listed newest first; checks that no request left the server and that the console shows no errors or policy violations.

---

## 6. Re-test after the review

```
ruff check .                                      All checks passed!
python -m pytest --cov --cov-branch               348 passed, 97% (PostgreSQL)
DATABASE=sqlite python -m pytest --cov ...        343 passed, 5 skipped, 96%
python scripts/mutation_check.py                  90 of 90 mutants caught (9 min 6 s)
docker compose build --no-cache web               14 s
docker compose down -v && docker compose up -d    site root 200 after 8 s
python scripts/demo.py                            36 of 36 checks passed in 4.2 s (29 s from the build)
node client_e2e.js                                16 of 16 browser checks passed
probe: Enter in the comment box                   nothing submitted, no console error
probe: two clicks, first answer delayed 1 s       shows the second request, 4 fields (was: the first, 9 fields)
probe: 11 logins in a minute                      "Request was throttled. Expected available in 55 seconds."
docker compose logs web | grep -i traceback       nothing
```

---

## 7. Code review: what was shortened and why

Code lines (no blank lines, comments or docstrings; for the HTML page, no comment lines) in the files touched this week:

| File | Start of Week 12 | After build | After review |
|---|---|---|---|
| `frontend/index.html` | – | 353 | **351** |
| `config/views.py` | – | 19 | 19 |
| `config/urls.py` | 13 | 13 | 13 |
| `config/settings.py` | 155 | 155 | 155 |
| `.dockerignore` | 9 | 10 | 10 |
| `accounts/.../seed_demo.py` | 96 | 102 | 102 |
| `ruff.toml` + `requirements-dev.txt` | 5 | 11 | 11 |
| `scripts/demo.py` | – | 238 | **235** |
| `scripts/tamper_demo.py` | 143 | **removed** | – |
| `scripts/mutation_check.py` | 247 | 268 | 268 |
| `tests/conftest.py` | 85 | 95 | 95 |
| `tests/test_accounts.py` | 83 | 87 | 87 |
| `tests/test_audit_accounts.py` | 197 | 198 | 198 |
| `tests/test_deployment.py` | 63 | 56 | 56 |
| `tests/test_demo.py` | – | 71 | 71 |
| **Total** | 1,096 | 1,676 (+580) | **1,671 (+575)** |

What the review changed:

1. **`move()` + `expect()` became one `step()`** in the demo. Every transition is now checked, including the three submits that were not (3 more checks for 3 fewer lines).
2. **The client's `option()` helper went** (it wrapped one built-in call), and `value === null || value === undefined` became `value == null`.
3. **One `isAdmin()`** instead of the same `roles.includes("ADMIN")` in three places.
4. **Three bugs fixed** (BUG-06 to 08): the non-atomic restore, the detail-panel race, Enter in the comment box. Two of these added lines.
5. **The 429 special case went** from the client: DRF's own message is more precise.
6. **The subprocess helper is shared** (`run_python` in `conftest.py`): `test_accounts.py` and `test_deployment.py` lost their own copies and four imports each, which is why `test_deployment.py` is shorter than earlier this week despite a new test.

The honest number: the review removed 5 lines from the build, not 12% as in Week 11. Most of this week's code is new and had little to shorten; the review's value was the three bugs. The largest single cut was a deletion during the build: `tamper_demo.py` (143 lines) is replaced by act 7.

---

## 8. Mutation check

**90 of 90 caught** (`python scripts/mutation_check.py`, exit status 0, 9 min 6 s): the 81 from Weeks 8 to 11, all still applying (K7 retargeted to the new route), plus E1 to E9:

```
CAUGHT   E1   the page runs any inline script                         2 failed, 341 passed, 5 skipped
CAUGHT   E2   a CRLF checkout breaks the page's own script            1 failed, 342 passed, 5 skipped
CAUGHT   E3   the site root accepts POST                              2 failed, 341 passed, 5 skipped
CAUGHT   E4   the page may talk to any site                           1 failed, 342 passed, 5 skipped
CAUGHT   E5   the page parses API text as HTML                        1 failed, 342 passed, 5 skipped
CAUGHT   E6   the page keeps tokens in storage                        1 failed, 342 passed, 5 skipped
CAUGHT   E7   the image leaves the demo client out                    1 failed, 342 passed, 5 skipped
CAUGHT   E8   seed_demo accepts a weak demo password                  3 failed, 340 passed, 5 skipped
CAUGHT   E9   an empty LOGIN_THROTTLE_RATE stops the project          1 failed, 342 passed, 5 skipped
CAUGHT   K7   the site root is a 404                                  5 failed, 338 passed, 5 skipped
```

There are no mutants inside `demo.py`'s act 7: mutants run on SQLite, where the end-to-end test skips act 7. Act 7 was checked on PostgreSQL by the test suite and against Docker.

---

## 9. Decisions made this week

The four from `week11_bugs.md` section E, taken as recommended (the coordinator passed on your instruction): keep `seed_demo` at every start (FIND-01); the tamper step goes through `docker compose exec db psql`, database unpublished (FIND-02); no second database user now (FIND-03); the external anchor stays out of scope (FIND-04). Decision card: the request-against-audit reconciliation check is **left out**, as you chose; act 7 shows its consequence.

New deviations from the SDLC report (added to PROJECT_STATE.md):

| # | Deviation | Why |
|---|---|---|
| 47 | `/` serves the demo client with a hash-based Content-Security-Policy | Report 7 places the client at the root; the policy is not in the report |
| 48 | The client keeps tokens in memory only; reloading logs out | Storage would outlive the page and be readable by any script |
| 49 | The demonstration is a script with PASS/FAIL checks (`scripts/demo.py`), plus the client by hand | A demonstration that can fail visibly; it also runs in the test suite |
| 50 | Act 7 tampers through `docker compose exec db psql` as the database superuser | The database is not published (week11 FIND-02) |
| 51 | `scripts/tamper_demo.py` removed; act 7 replaces it | One place that rewrites the audit table |
| 52 | `seed_demo` enforces Django's password rules on `DEMO_PASSWORD` | One of the demo users is a superuser |
| 53 | Lint rules pinned (`ruff.toml`, `ruff==0.17.7`) | "Clean" must mean the same thing on every machine |

---

## 10. Where this design will fail (tech-lead review)

1. **The client is untested by the suite where it matters.** `pytest` checks the page as text (policy, forbidden calls, paths that exist). Its behaviour, the very thing a demo shows, was checked by hand in Chromium. BUG-02 and BUG-07 would both have passed all 348 tests. Adding Playwright to the project would fix that, at the cost of Node in the toolchain.
2. **The demonstration's tamper act is a loaded gun.** It rewrites audit rows as the database superuser and trusts `try/finally` to put them back. It is safe on a demo stack; on a stack that other people are using it can collide with their writes (latent 3). It says so in its help, and nothing stops someone from pointing `--psql` at production.
3. **Ten logins a minute per address will ambush a live demo.** The script uses six. A presenter who runs it, opens the browser and logs in as four users in a row will see "Request was throttled" in front of the audience. Documented; the fix is to wait, which is awkward on stage.
4. **The hash formula now lives in three places.** If it changes, the server, `smoke_week6.py` and `demo.py` must change together. The scripts would fail loudly, which is the right failure, but it is still duplication.
5. **A single HTML file grows badly.** 351 lines is fine. The next feature (rejecting with a required comment, editing a draft, an admin screen for workflows) pushes it towards a framework, and a framework brings a build step the report does not budget for.

### Harsh truth

"Runs in five minutes without errors" was met in seconds, which says the criterion was too weak, not that the work is strong. A demonstration that prints PASS for every line proves the script agrees with the server; it does not prove either is right. What gives this week's run weight is that the same script runs inside the test suite against a fresh database, that act 7 attacks the real table through the real database, and that it prints the two attacks the design does **not** catch instead of hiding them. Present those two `[INFO]` lines; an examiner who knows hash chains will ask about them anyway.

The other truth is about the client. It is a demo client, written defensively (no HTML parsing of API data, no stored tokens, a strict policy), and it found three real bugs only when a browser drove it. That is the argument for end-to-end browser tests, and this project does not have them in its suite.

---

## 11. Questions to test yourself

1. Why does the page's policy list the script by hash instead of allowing `'self'` and moving the script to a separate file? What would each choice protect against?
2. A request is titled `<img src=x onerror=alert(1)>`. Trace what happens in the list and in the detail panel, and name the two separate defences.
3. Why does act 7 run psql inside the database container instead of publishing port 5432 for the demo?
4. In the "edit and re-hash" attack, why is the break reported at entry *k+1*, not *k*? What would an attacker have to do to make verification pass, and what then still catches it?
5. Why does `put_back()` need `psql -1`? Describe the failure without it.
6. Click request A, then quickly request B, and A's answer arrives last. What did the old `showDetail()` show, and which line prevents it now?
7. Why are forms read as `form.elements.title` and not `form.title`?
8. `LOGIN_THROTTLE_RATE=` is in your `.env`. What did that do before this week, and why does `or` fix it where a default argument would not?
9. `test_every_path_the_page_calls_exists` resolves the page's paths with `${...}` replaced by `1`. What kind of change does it catch, and what kind does it miss?
10. The demo passes 36 of 36. Name two things about FlowGuard that are still not proven by that.

---

## What comes next

Week 12 is the last week of the plan: the SDLC report's eleven build days (5.3) are Weeks 2 to 12 in these logs. The system, the client, the demonstration and the documents are complete; open items are listed in `week12_bugs.md` section F and in PROJECT_STATE.md.
