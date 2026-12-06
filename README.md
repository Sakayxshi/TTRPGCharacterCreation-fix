**Area 5: Authentication and access control** · [MariaDB student projects, fall 2026](https://mariadb.org/bachelor_hackathon_2026-09/)

# Tabletop Characters

A character creator for three tabletop role-playing games: The Witcher TRPG, Vampire: The Masquerade (5th edition) and Cyberpunk 2020. A Game Master creates a game, players join it with a code, and each player builds a character step by step.

The point of the project is **who may see and change what**. Players see their own character in full, only the basics of everyone else's, and a backstory only if its owner shares it. The GM sees everything in their own games. These rules are enforced **inside MariaDB**, not by the website: every user is a real MariaDB account, users cannot touch any table directly, and every read and write goes through a view or procedure that checks who is asking.

[![Database security tests](https://github.com/Sakayxshi/TTRPGCharacterCreation/actions/workflows/database-tests.yml/badge.svg)](https://github.com/Sakayxshi/TTRPGCharacterCreation/actions/workflows/database-tests.yml)

- **Project page and playable demo:** https://sakayxshi.github.io/ttrpg.github.io/ (the demo runs in the browser without a database)
- **Author:** Omar Aslan, Databases (CO-560), Constructor University

### What it looks like

Each game has its own look, modelled on its paper character sheet.

| | |
|---|---|
| ![The Witcher character sheet: statistics, derived values grouped by health, movement, unarmed and magic, and skills with level and base](docs/screenshots/witcher-sheet.webp) | ![Vampire: The Masquerade character sheet with dot ratings for attributes, skills and disciplines](docs/screenshots/vampire-sheet.webp) |
| The Witcher: character sheet | Vampire: The Masquerade: character sheet |
| ![The Witcher creator, step 1: choosing a race, with each race's perks](docs/screenshots/witcher-creator.webp) | ![Vampire creator: placing attribute dots, with counters showing how many are placed at each level](docs/screenshots/vampire-creator.webp) |
| The Witcher: step-by-step creator | Vampire: attribute step |

![Cyberpunk 2020 creator, step 5: style and origins, each choice with a 1d10 roll button](docs/screenshots/cyberpunk-creator.webp)

---

## Run it

### With Docker (any system)

You need Docker with Compose. One command makes the certificates, starts **MariaDB 13.1** with the whole database loaded, and starts the website.

```bash
git clone https://github.com/Sakayxshi/TTRPGCharacterCreation.git
cd TTRPGCharacterCreation
cp .env.example .env                 # then change the root password in .env
docker compose up -d --wait          # certificates, MariaDB 13.1 (runs sql/01 to sql/05), website
```

Then open **http://localhost:8080** and log in with one of the demo accounts below.

To run the tests:

```bash
docker compose exec db bash /tests/security_tests.sh    # the database: 66 checks
bash tests/backend_tests.sh                             # the website's API: 31 checks (needs bash and curl)
```

The first logs in to MariaDB as each demo account and checks that allowed actions work and forbidden ones are refused; the second does the same through the website's API, like a browser would. They end with `66 passed, 0 failed` and `31 passed, 0 failed`, and exit with an error code if any check fails. Both run on GitHub on every push (badge above). Their output on **MariaDB 13.1.2** is saved in [`tests/results-mariadb-13.1.txt`](tests/results-mariadb-13.1.txt) and [`tests/results-backend.txt`](tests/results-backend.txt).

- **Port in use?** The website is on port **8080** and the database on **3307**, so it doesn't clash with a MariaDB you already run on 3306. Change `WEB_PORT` or `MARIADB_PORT` in `.env` if needed.
- **Start over:** `docker compose down -v` deletes everything; `up` loads it fresh.
- **Open a shell as a demo user:** `docker compose exec db mariadb -h 127.0.0.1 --ssl-ca=/certs/ca.pem -u player_ciri -pdemo-ciri-2026`, then `SET ROLE forge_user;`
- **Read the audit log:** `docker compose exec db tail -n 20 /var/lib/mysql/server_audit.log`
- **Unblock an account after 5 wrong passwords:** `docker compose exec db mariadb -u root -p -e "FLUSH PRIVILEGES"`

The image is the MariaDB Foundation's 13.1 preview build, `quay.io/mariadb-foundation/mariadb-devel:13.1`. MariaDB 13.1 is needed for `DENY`; to try another image, set `MARIADB_IMAGE` in `.env`. Server settings are in [`docker/mariadb.cnf`](docker/mariadb.cnf) (login lockout, audit log) and [`docker/tls.cnf`](docker/tls.cnf) (our own certificate).

### On Windows without Docker

Install MariaDB 13.1, open the "Command Prompt (MariaDB 13.1)" and run `setup.bat` from the project folder. It feeds `sql/01` to `sql/05` to the server and asks for the root password once. For the login lockout and the audit log, copy the `[mariadb]` lines from `docker/mariadb.cnf` into your server's `my.ini` and restart it.

Then start the website (Python 3.10 or newer):

```bat
pip install -r backend\requirements.txt
python backend\app.py
```

and open http://localhost:8080. Without Docker the server uses the certificate MariaDB generates for itself; the connection is still encrypted, but the backend can't verify the certificate. For that, run `python backend\make_certs.py certs`, point the server's `ssl_ca`, `ssl_cert` and `ssl_key` at the files (see `docker/tls.cnf`), and start the backend with `set DB_SSL_CA=certs\ca.pem`.

### Demo accounts

| Account | Password | Who it is |
|---|---|---|
| `gm_vesemir` | `demo-vesemir-2026` | GM of the Witcher and Vampire games |
| `player_ciri` | `demo-ciri-2026` | Player in all three games |
| `player_lambert` | `demo-lambert-2026` | Player in the Witcher game, GM of the Cyberpunk game |
| `outsider_zoltan` | `demo-zoltan-2026` | In no game at all |

These are demo passwords for a local test database. Never reuse them anywhere real.

---

## Who sees what

| Looking at… | Basics (name, race, clan, role) | Full sheet | Backstory |
|---|---|---|---|
| Your own character | yes | yes | yes |
| Another player's character in your game | yes | **no** | only if its owner shares it |
| Any character in a game you run (GM) | yes | yes | yes |
| A game you're not part of | **no** | **no** | **no** |

In Cyberpunk a player can also hide their real name or their handle from the other players (never both). The GM always sees both.

## How MariaDB enforces it

| MariaDB feature | Where | What it does here |
|---|---|---|
| **One MariaDB account per user, ED25519** | `sql/03_accounts.sql` | Signing up creates a real account with `IDENTIFIED VIA ed25519`. The `users` table has no password column, so a copy of our tables holds nothing to crack. |
| **TLS required, with our own CA** | `sql/03_accounts.sql`, `backend/make_certs.py` | Every user account is created with `REQUIRE SSL`, so an unencrypted login is refused. The Docker setup makes its own certificate authority and a server certificate for the database; the backend and the tests check the database's certificate and host name against that CA, so nobody in between can pretend to be the database. (Without it, MariaDB 11.4 and later still turn TLS on with a self-generated certificate.) |
| **Lockout after wrong passwords** | `docker/mariadb.cnf` | `max_password_errors = 5`: after five wrong passwords in a row an account is blocked, even for the right password, until an admin runs `FLUSH PRIVILEGES`. |
| **Audit log** | `docker/mariadb.cnf` | The `server_audit` plugin records every login attempt, failed ones included, and every query with its result code, so a refused query leaves a trace with its error number. |
| **A role with no default** | `sql/03_accounts.sql` | All users get the role `forge_user`, which is off until a session runs `SET ROLE forge_user`. A login alone can read nothing. |
| **`DENY` (new in 13.1)** | `sql/03_accounts.sql` | The role gets `SELECT, EXECUTE` on the whole schema, then `DENY SELECT` on all 11 private tables and `DENY EXECUTE` on `register_user`. A deny beats the schema-wide grant, so only the lookup tables, views and allowed procedures stay open. |
| **Locked owner accounts** | `sql/03_accounts.sql` | Views and procedures belong to `forge_owner` and `forge_admin`, which have `ACCOUNT LOCK`: nobody can log in as them. |
| **Definer views that check the caller** | `sql/04_views.sql` | 12 views with `SQL SECURITY DEFINER`. Each one reads the logged-in account with `USER()` and returns only that user's rows: their games, their full sheets, and other characters' public fields. |
| **Procedures for every write** | `sql/05_procedures.sql` | Creating or joining a game, saving a character, sharing a backstory: each is a procedure that checks the caller and the game rules, uses a transaction, and refuses with a clear message (`SIGNAL`). |
| **Safe sign-up** | `sql/03_accounts.sql` | `register_user` checks the name with a regex, builds `CREATE USER` with `QUOTE()`, and drops a half-created account if anything fails. Only the `forge_registrar` account may call it. |
| **Rules in the tables** | `sql/01_schema.sql` | `CHECK` constraints (username format, stat ranges, at least one Cyberpunk name visible), `ENUM`s, generated columns for derived stats, and a composite foreign key that only lets **players** of a game own a character there, so a GM can't. |

## How the website talks to MariaDB

The website's backend (`backend/app.py`, Python with Flask) has **no database account of its own** that can read data. When you log in, it opens a MariaDB connection **as you**, with your username and password, over TLS, and runs `SET ROLE forge_user`. Every later request runs on that connection, so MariaDB itself decides what you get: the backend only ever selects from the views and calls the procedures, and it has no way to see more than you could.

- **Your password** is used once, to open the connection, and then forgotten. The browser only gets a random session token in an `HttpOnly`, `SameSite=Strict` cookie; the connection is closed when you log out or after 30 minutes of inactivity.
- **Signing up** uses the `forge_registrar` account, whose only right is to call `register_user`. It can't read anything.
- **Errors** come back with MariaDB's own message, so when a procedure refuses something (`SIGNAL`), the page shows exactly that rule. A wrong password only says "Wrong username or password".
- **The website serves only its pages, styles and scripts.** `sql/`, `.env` and everything else return 404 (tested). Writes must be JSON from the same site, and pages carry a `Content-Security-Policy`.

`js/api.js` is now a thin client: one `fetch` per view or procedure. (Before the backend existed, it simulated the database in the browser; that version only lives on in the online demo.)

## What the tests check

`tests/security_tests.sh` runs 66 checks in 12 groups, each as the account that would really do it:

- **login:** right and wrong passwords, locked accounts refused, every demo account on ED25519, no password column
- **role:** nothing readable before `SET ROLE`
- **deny:** `SELECT`, `INSERT` and `UPDATE` on the tables refused, `register_user` refused for players, lookup tables still readable
- **views:** each user sees only their own games and sheets, backstories shown or hidden correctly, the GM sees all
- **register:** sign-up works, creates an ED25519 account, refuses bad names, SQL injection attempts and short passwords, and leaves nothing behind when refused
- **rules:** wrong join codes, GMs joining their own game, double joins, GM characters, illegal race and profession pairs, a wrong Vampire attribute spread, changing someone else's character
- **cyberpunk:** a hidden real name is hidden from other players but not from the owner or the GM
- **schema:** `CHECK` constraints refuse bad data even for root
- **tls:** user connections are encrypted, the server's certificate is verified against our own CA, an unencrypted login is refused, and new accounts require TLS too
- **lockout:** five wrong passwords block an account, even for the right password, and `FLUSH PRIVILEGES` unblocks it
- **audit:** the plugin is active, a failed login is logged, and a refused query is logged with its error code
- **auth-methods:** how `mysql_native_password`, `ed25519` and `parsec` store the same password (see below)

`tests/backend_tests.sh` runs 31 checks against the website's API, the way a browser would: logging in and out, wrong passwords, each user getting only their own games and sheets, procedure rules coming back as their message, sign-up through `register_user`, requests from other websites refused, the session cookie's flags, and that the SQL files and `.env` are never served.

**Proof that `DENY` does the work:** a second job in the same GitHub workflow loads the database on MariaDB 13.1 with every `DENY` line removed and runs the same tests. It passes only if exactly the 8 checks of the `deny` group fail and nothing else. Result: 58 passed, 8 failed, all 8 in the `deny` group, saved in [`tests/results-without-deny-mariadb-13.1.txt`](tests/results-without-deny-mariadb-13.1.txt). Without `DENY`, a player can read every table: the output shows Ciri reading other users' names and another player's private backstory. `INSERT` and `UPDATE` stay refused either way, because the role was never granted them. So `DENY` is the only thing between a player and the private tables.

## How the login methods store a password

The test creates two accounts per method, both with the same password, and compares what MariaDB stores (results from MariaDB 13.1.2):

| Method | Same password, same stored value? | What that means |
|---|---|---|
| `mysql_native_password` | **yes** | No salt. The stored value is simply `SHA1(SHA1(password))`, which anyone can compute, so one precomputed table cracks every account at once. The hash also works as a credential by itself: whoever steals it can log in without knowing the password. |
| `ed25519` (used here) | **yes** | Still no salt, so equal passwords are visible as equal. But the server only stores a public key: the password never reaches the server, and a stolen value can't be used to log in. |
| `parsec` (new in 11.6) | **no** | Salted, with a deliberately slow key derivation, and it keeps ED25519's advantages. Identical passwords look different. |

So ED25519 fixes the worst problem of the old method (a stolen hash logs you in), but not the missing salt. PARSEC fixes both, which makes it the better choice for a new system once the client libraries that connect to it support it.

## Things we ran into

- **`CREATE OR REPLACE DATABASE` fails with error 1451** when foreign key checks are on, because the old tables are dropped in no particular order. The schema switches the checks off for that one statement only.
- **A definer needs `EXECUTE` on its own routines.** Views and procedures run as `forge_owner`, so that locked account is granted `EXECUTE` on the schema; otherwise procedures calling `my_user_id()` fail.
- **`SET DEFAULT ROLE` for another user needs write access to the `mysql` database.** Rather than give `register_user` that, new accounts get no default role, and every session runs `SET ROLE forge_user` itself.
- **`max_password_errors` also applies to connections from 127.0.0.1.** The test's account is blocked over TCP from inside the server's own container.
- **Inside a definer object, `USER()` and `CURRENT_USER()` differ.** `CURRENT_USER()` is the definer (`forge_owner`); `USER()` is the account that logged in. The views use `USER()`, which is what makes per-user filtering possible.

## The database

16 tables. Every character has one row in `characters` (shared fields) plus one row in its game's own table (an ISA hierarchy).

- **Shared:** `users`, `game_sessions`, `session_players` (who plays where), `characters`
- **The Witcher:** `witcher_characters`, `witcher_skills`, `witcher_character_skills`
- **Vampire:** `vtm_characters`, `vtm_skills`, `vtm_disciplines`, `vtm_clan_disciplines`, `vtm_character_skills`, `vtm_character_disciplines`
- **Cyberpunk:** `cyberpunk_characters`, `cyberpunk_skills`, `cyberpunk_character_skills`

| File | Contents |
|---|---|
| `sql/01_schema.sql` | Tables and constraints |
| `sql/02_seed.sql` | Skill lists for the three games, plus demo users, games and characters |
| `sql/03_accounts.sql` | Accounts, the role, `DENY` rules, `register_user` |
| `sql/04_views.sql` | The 12 views users read through |
| `sql/05_procedures.sql` | The procedures users write through |
| `backend/app.py` | The website's backend: one MariaDB connection per logged-in user |
| `backend/make_certs.py` | Makes our own CA and the database's certificate |
| `js/api.js` | The pages' client for the backend: one call per view or procedure |
| `tests/security_tests.sh` | The 66 database checks |
| `tests/backend_tests.sh` | The 31 website API checks |
| `tests/results-mariadb-13.1.txt`, `tests/results-backend.txt` | Their output on MariaDB 13.1.2 |
| `tests/results-without-deny-mariadb-13.1.txt` | The same checks with every `DENY` removed: exactly 8 failures |
| `docs/screenshots/` | The screenshots above |
| `docker/mariadb.cnf`, `docker/tls.cnf` | Server settings: login lockout, audit log, our own certificate |
| `docker-compose.yml`, `setup.bat` | Two ways to run it |

## Status

- **Done:** database, accounts and access rules, TLS with our own CA, login lockout, audit log, the website (home page, lobby, step-by-step creators for all three games, character sheets) and its backend, which connects to MariaDB as the logged-in user. Database and API tests run on GitHub on every push.
- **Planned:** switching user accounts from ED25519 to PARSEC. The backend's driver (PyMySQL) supports ED25519 but not PARSEC yet.

## Use of AI

AI (Claude) was used during this project: for the website's HTML, CSS and JavaScript, for the Python backend, for drafting parts of the test scripts, and for explanations while learning.

## Licence

MIT, see [LICENSE](LICENSE). The Witcher, Vampire: The Masquerade and Cyberpunk belong to their publishers; this is a non-commercial student project.
