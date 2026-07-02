# Local WebUI Port Design

## Goal

Avoid the local port 8000 conflict by running this project's WebUI at
`http://127.0.0.1:18000`.

## Scope

- Change only the local `.env` setting from `WEBUI_PORT=8000` to
  `WEBUI_PORT=18000`.
- Keep repository defaults, Docker examples, tests, and documentation unchanged.
- Restart the local WebUI process so the new environment value is loaded.

## Verification

- Confirm `.env` contains exactly one active `WEBUI_PORT=18000` entry.
- Start the WebUI and verify its health endpoint responds on port 18000.
- Confirm the browser entry point is `http://127.0.0.1:18000`.

## Rollback

Restore `WEBUI_PORT=8000` in `.env` and restart the process.
