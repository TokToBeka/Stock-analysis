# Local WebUI Port Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run this local checkout's WebUI on port 18000 instead of port 8000.

**Architecture:** Use the existing `WEBUI_PORT` environment setting in the ignored local `.env` file. Repository defaults and shared source files remain unchanged, while the restarted process loads the new local port.

**Tech Stack:** dotenv configuration, Python WebUI server, PowerShell verification

---

### Task 1: Change And Verify The Local Port

**Files:**
- Modify: `.env:406`

- [ ] **Step 1: Confirm the current setting**

Run: `Select-String -Path .env -Pattern '^WEBUI_PORT='`

Expected: exactly one match containing `WEBUI_PORT=8000`.

- [ ] **Step 2: Change the local setting**

Replace the active setting with:

```dotenv
WEBUI_PORT=18000
```

- [ ] **Step 3: Verify the configuration**

Run: `Select-String -Path .env -Pattern '^WEBUI_PORT='`

Expected: exactly one match containing `WEBUI_PORT=18000`.

- [ ] **Step 4: Restart and verify the WebUI**

Stop this project's existing WebUI process, then run its normal startup command. Open `http://127.0.0.1:18000` and confirm the health endpoint responds successfully.

- [ ] **Step 5: Confirm repository scope**

Run: `git status --short`

Expected: `.env` is absent because it is local and ignored; only the committed planning document may appear in repository history.
