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
