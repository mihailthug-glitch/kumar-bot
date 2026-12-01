# Jarviss invite-only authentication

Jarviss API authentication is per Telegram user. The shared `JARVIS_TOKEN` is no longer accepted.

## Requirements

- The bot must have `DATABASE_URL` configured for PostgreSQL.
- `asyncpg` is already listed in `requirements.txt`.
- On startup, `jarviss_auth.init()` creates `jarviss_invites` and `jarviss_tokens`.
- If PostgreSQL is unavailable or not configured, Jarviss authentication fails closed. The rest of Kumar can continue starting, but `POST /jarvis` returns 401.

## Owner commands

Run these commands in a private chat with Kumar:

- `/jarviss_invite TELEGRAM_ID` — create a 24-hour, one-use invitation for that Telegram account and DM it to the target user. The target must have started the bot first.
- `/jarviss_users` — list Telegram IDs and whether each account has an active token.
- `/jarviss_revoke TELEGRAM_ID` — revoke all active tokens for that account.
- `/jarviss_reset TELEGRAM_ID` — revoke old tokens and issue a replacement token by private message.

Only the configured Kumar owner (`OWNER_TELEGRAM_ID`) can use administrative commands.

## User flow

1. User opens a private chat with Kumar and sends `/start`.
2. User sends `/jarviss_me` and shares the displayed Telegram ID with the owner.
3. Owner runs `/jarviss_invite TELEGRAM_ID`.
4. Kumar sends a one-time activation code to the invited account.
5. User sends `/jarviss_activate CODE` in the private chat.
6. Kumar returns a personal `jv1_` token once. User pastes it into Jarviss.

Invitations expire after 24 hours and are bound to the target Telegram ID. Activation consumes the invitation and revokes any previously active token for that user.

## Token handling

- Tokens are generated with Python's cryptographically secure `secrets` module.
- Only SHA-256 token hashes are stored in PostgreSQL.
- The raw token is shown once in a private Telegram chat.
- The Android app must send it as `Authorization: Bearer <token>` to `POST /jarvis`.
- The API updates `last_used_at` on successful authentication.
- Never put a user token in the APK, source code, GitHub Actions logs, or shared screenshots.

## Deployment checklist

1. Merge this change only after reviewing the diff.
2. Deploy the Kumar bot service with PostgreSQL `DATABASE_URL` available.
3. Confirm logs contain `[Jarviss auth] PostgreSQL invite-only auth ready`.
4. Remove the obsolete `JARVIS_TOKEN` environment variable from the hosting service. The new code does not use it.
5. Invite one test Telegram account and verify valid token -> HTTP 200 and revoked token -> HTTP 401.
6. Only then distribute the updated Jarviss APK.

The old shared token is intentionally rejected by the new API. Rotate/revoke it at its issuing service if it may have been exposed.

## Login/password accounts (self-registration)

Users can now register inside the Jarviss app with a login and password, with no Telegram invitation.
The old invite tokens (`jv1_`) keep working.

Endpoints (JSON, HTTPS): `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`.
Implementation: `jarviss_accounts.py`; tests: `test_jarviss_accounts.py`.

- Passwords are stored only as scrypt hashes in PostgreSQL (`jarviss_accounts`).
- Access tokens (`jva_…`) are HMAC-signed and valid for 1 hour. The signing key is derived from `JARVISS_AUTH_SECRET`
  (recommended; set any long random string) or, if it is not set, from `BOT_TOKEN`. Changing the secret logs everyone out of their access tokens (refresh keeps working).
- Refresh tokens (`jvr_…`) live 90 days, only their SHA-256 is stored in `jarviss_sessions`, and each refresh rotates them.
- Login/password accounts get a **negative** user id (`-account_id`) so they never collide with Telegram IDs or create Kumar economy profiles.
  Consequence: Kumar Messenger is available only to Telegram-token users.
- Abuse limits: 5 registrations/hour per IP, 10 login attempts/10 min per username, 40 AI requests/min and 90 TTS requests/min per user.

Environment variables:

| Variable | Meaning |
|---|---|
| `JARVISS_AUTH_SECRET` | optional; key for signing access tokens (falls back to `BOT_TOKEN`) |
| `JARVISS_OPEN_REGISTRATION` | `0` closes self-registration (default `1`, open) |

Deploy check: logs must contain `[Jarviss auth] login/password accounts ready`.
Quick test: `curl -s -X POST https://HOST/auth/register -H 'Content-Type: application/json' -d '{"username":"test_user","password":"longpassword1"}'`
