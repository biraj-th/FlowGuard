# FlowGuard Week 1 walkthrough: orientation and environment setup

**Done when:** the SDLC report's plan (5.3) has no step for this week; its first build step (Day 1) is Week 2. The check for Week 1 is that the tools the project starts from run: Python 3.12, Git and Django answer with their versions (section 3).

**What this week covered,** as the internship report's weekly log (Table 3.2, Week 1) records it: onboarding, agreeing the internship's goals with the mentor, and installing Python, Django and Git.

No code was written this week, so there is nothing in the repository from it, and no command output was captured at the time. This log therefore quotes no outputs. It sets out the plan the next eleven weeks follow and the environment they start from, so you can rebuild that starting point and check it yourself.

---

## 1. The plan the logs follow

The design, the requirements (FR1 to FR12, NFR1 to NFR7), the test cases (TC01 to TC17) and the build plan are in the SDLC report. Its plan (5.3) has eleven build steps, numbered by day; in these logs each step is one week:

| Week | Plan step (SDLC 5.3) | Goal | Done when |
|---|---|---|---|
| 1 | – | Orientation and environment setup | The tools run (this log) |
| 2 | Day 1 | Project setup, custom User, Team, Role, JWT login | A user can log in and receive a token |
| 3 | Day 2 | Workflow models: Workflow, State, Transition with allowed roles, and Request | The admin can define a leave-approval workflow |
| 4 | Day 3 | Transition API with role checks | Submit and approve work; wrong roles receive 403 |
| 5 | Day 4 | Object-level checks and request history | Cross-team approval is blocked |
| 6 | Day 5 | Hash-chained audit log written on every transition | Every action creates a chained entry |
| 7 | Day 6 | Verification endpoint and tamper demonstration | Editing a database row makes verification report the broken link |
| 8 | Day 7 | Tests for permissions, transitions and tampering | About 15 to 20 tests pass |
| 9 | Day 8 | Expense workflow with amount-based routing to finance | Two workflows run without changes to the engine code |
| 10 | Day 9 | PostgreSQL, OpenAPI documentation, filtering and pagination | The documentation page works and lists filter by status |
| 11 | Day 10 | Docker Compose and README | `docker compose up` runs the whole system |
| 12 | Day 11 | Bug fixes, clean-up and demonstration script | The full demonstration runs in five minutes without errors |

Each of Weeks 2 to 12 has two files in `docs/`: `weekNN_walkthrough.md` (what was built and why, step by step) and `weekNN_bugs.md` (every error and how it was fixed). `PROJECT_STATE.md` is the running record of files, routes, test results and deviations from the report.

---

## 2. The tools, and why each one

| Tool | Version used | Why | First used |
|---|---|---|---|
| Python | 3.12 (3.12.3 when Week 2 was built; the Docker image uses 3.12) | The SDLC report names Python 3.12 | Week 2 |
| Git | any recent version | Keeps a history of every change; the project is on GitHub | Week 2 |
| Django | 5.2.20, the long-term-support line | The report says "Django 5"; 5.2 is supported until April 2028 | Week 2 |
| A code editor | your choice (for example VS Code) | Editing and searching the project | Week 2 |
| PostgreSQL | 16 | The report's database; SQLite until then | Week 10 |
| Docker Desktop | with Compose | Runs the whole system with one command | Week 11 |

Django, Django REST Framework and the other Python packages are not installed by hand: from Week 2 they are pinned in `requirements.txt` (and the test tools in `requirements-dev.txt`) and installed into a virtual environment, so every machine gets exactly the same versions. Week 2's walkthrough explains why the versions are pinned.

---

## 3. Setting up the environment, step by step

Commands are for Windows PowerShell; on Linux or macOS use `python3` for `py -3.12` and `source .venv/bin/activate` for the activation line.

1. **Install Python 3.12** from python.org. On Windows, tick "Add python.exe to PATH" in the installer. Check:

   ```powershell
   py -3.12 --version          # Python 3.12.x
   ```

2. **Install Git** from git-scm.com, then tell it who you are (this name and address go into every commit):

   ```powershell
   git --version
   git config --global user.name "Your Name"
   git config --global user.email "you@example.com"
   ```

3. **Create a folder and a virtual environment.** A virtual environment is a private copy of Python for one project, so its packages never clash with another project's:

   ```powershell
   mkdir flowguard; cd flowguard
   py -3.12 -m venv .venv
   .venv\Scripts\activate      # the prompt now starts with (.venv)
   ```

   If PowerShell refuses to run the activation script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

4. **Install Django and check it:**

   ```powershell
   pip install Django==5.2.20
   django-admin --version      # 5.2.20
   ```

5. **Start the Git history:** `git init`. Week 2 creates the project inside this folder (`django-admin startproject config .`) and makes the first commit.

To get the finished project instead of starting empty: `git clone` the repository, create and activate the virtual environment as in step 3, then `pip install -r requirements-dev.txt`. The README covers the rest.

---

## 4. Where setup problems were met later

Nothing failed in Week 1 that was written down. The environment problems that did come up are logged in the week they happened; see `week01_bugs.md` for the list.

---

## 5. Questions to test yourself

1. Why does the project use a virtual environment instead of installing Django for the whole computer?
2. What does `git config --global user.email` change, and where will that address appear?
3. Why Django 5.2 and not the newest Django release?
4. The plan's Day 1 is Week 2 in these logs. Which week built the hash-chained audit log, and which plan day is that?

---

## What Week 2 builds on

Week 2 (the plan's Day 1) creates the Django project in this environment: the custom User, Team and Role models and JWT login, done when "a user can log in and receive a token".
