# FlowGuard Week 1 bug and error log

**No errors are recorded for Week 1.** It was orientation and environment setup (see `week01_walkthrough.md`); no code was written and no log was kept at the time, so there is nothing to report here, and nothing has been added after the fact.

## Setup problems met in later weeks

The environment and setup problems that did come up are logged in the week they happened. This list collects them, because they are the ones a fresh setup is most likely to meet again.

| Week | Log entry | Problem |
|---|---|---|
| 2 | `week02_bugs.md` TRAP-01 | Switching to a custom user model after the first `migrate` breaks the database; the custom model must exist before the first migration (reproduced on purpose; FlowGuard avoided it) |
| 2 | `week02_bugs.md` TRAP-02 | `django-admin startproject` writes a real secret key into `settings.py`; it was moved to `.env` |
| 5 | `week05_bugs.md` ENV-01 | The machine's default `python3` was 3.13; the virtual environment was built on Python 3.12, the version the report names |
| 8 | `week08_bugs.md` ENV-01 | A PostgreSQL database created as `SQL_ASCII` could not store `é` in an audit payload; the database must be UTF-8 (since Week 10 a system check refuses anything else) |
| 8 | `week08_bugs.md` ENV-03 | A fresh copy of the project has no `.env`; copy `.env.example` first |
| 11 | `week11_bugs.md` ENV-01 | The Docker daemon was not running |
| 11 | `week11_bugs.md` FAIL-01 to FAIL-07 | `docker compose up` with missing values, the example secret key, a changed database password, Windows line endings, the database stopping, the login limit, a host name that is not allowed: each reproduced on purpose, each with its message |

The README's troubleshooting table gives the fix for each problem a user is likely to see.
