# Local accounts and permissions

The first server startup adds account and session tables and an actor column to the existing database. Start the server before creating an administrator. Use the same database settings in both terminals. There is no public registration or default account.

| Environment | First administrator command |
| --- | --- |
| Windows demo | `.\.venv\Scripts\python.exe -m backend.auth` |
| Linux demo | `python -m backend.auth` |
| Approved isolated Linux lab | `python -m backend.auth --lab` with the same `OPSPILOT_LAB_DB` |
| Running demo container | `docker exec -it CONTAINER_NAME python -m backend.auth` |

Use 3–32 lowercase letters, digits, underscores or hyphens, starting with a letter. Keep your password private. The command refuses to create a second account. Sign in and use **Users** to add other accounts. Keep another trusted administrator available because there is no password recovery flow.

| Permission | Viewer | Operator | Admin |
| --- | --- | --- | --- |
| Dashboard, charts and incident evidence | Yes | Yes | Yes |
| Acknowledge and resolve | No | Yes | Yes |
| Audit log | No | No | Yes |
| Start or recover synthetic failures | No | No | Yes |
| Create accounts, change roles, disable or enable users | No | No | Yes |

Changing an account's access revokes all its sessions. Admins cannot change their own access. Disabling an account preserves its name in incident history. The audit log identifies manual incident actions, automated CPU decisions and unattributed legacy records. Account administration itself is outside this incident log.

## Follow a request

1. [Access.tsx](../frontend/src/Access.tsx) checks `GET /api/session`. The setup notice directs you to the terminal when there are no accounts.
2. [auth.py](../backend/auth.py) verifies the salted scrypt password hash. Ten failed logins within a minute temporarily throttle the entire server process. The server stores a digest of a random session ID. The browser gets an HttpOnly, SameSite=Strict cookie scoped to /api for eight hours. Signing out revokes that session.
3. Browser writes require `X-OpsPilot: 1`. When an Origin is supplied it must match the HTTP host. The lab also checks the loopback peer and exact host. Use the built dashboard for lab mode.
4. Each protected operation checks the database for an enabled user and an unexpired session. The server checks permissions again inside the incident write transaction. It records the username from that session. Viewer and operator responses contain an empty audit list.
5. The health endpoint stays public. Collector ingestion still requires its own bearer credential in the lab. Neither credential substitutes for the other.

## Local scope and verification

HTTP cookies on loopback do not provide transport encryption or isolation between ports on the same hostname. Avoid running untrusted services on the same host. Keep the database private. This build is unsuitable for public deployment. Before upgrading, stop older servers and back up the database. For rollback restore the matching build and pre-upgrade database offline. Older versions do not enforce these permissions.

The backend suite includes [permission tests](../backend/tests/test_auth.py). With a frontend build, Playwright and Chromium available, run `python -m backend.tests.check_access` from the repository root. Set `BROWSER_CHANNEL=msedge` for installed Edge. It starts a temporary synthetic server with generated test accounts and discards the database on exit.
