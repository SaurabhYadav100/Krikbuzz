# Krikbuzz Live
FastAPI, PostgreSQL, plain JS.

## Run
Create `.env`: `JWT_SECRET` (32+ random characters), `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `LLM_API_KEY` (Groq), `LLM_MODEL` (any current chat model).
`docker compose up --build`, then open http://localhost:8000.
Without an LLM key: template commentary, keyword Q&A, word-list moderation.

Tests: `python -m pytest` (contract tests need the app running; `BASE_URL` points them elsewhere).

## Walkthrough answers
**Missed balls:** the socket subscribes first, then reads `seq > since` from Postgres, then drains its queue, skipping seqs already sent.
**Invented stats:** for Q&A the LLM only picks an intent; SQL data and Python templates produce the answer. Commentary with a digit not in the ball data is replaced by a template. (Spelled-out numbers are not checked.)
**At 100,000 fans:** first the per-process socket fan-out (CPU, file descriptors), then full replays with `since=0` on an endless match. Next steps: more instances (Postgres LISTEN/NOTIFY already fans out to all; move to Redis pub/sub later), paged replay, cached snapshots.

## Choices
A "next" bucket means an adjacent one. Innings and seq keep increasing as the demo loops.

## Not done
AI innings summary, push notifications, PWA, voice. `ask` covers the current innings only.

## Live data (T20)
Add `SPORTMONKS_TOKEN` and `SPORTMONKS_FIXTURE` (fixture id) to `.env`, restart, open `/?match=live`.
`LIVE_POLL` sets the seconds between calls (default 10). Use a fresh database when changing fixture.
Not handled: corrections to earlier balls, super overs.

## Replay a past match (T20)
Download a match as JSON from cricsheet.org, set `REPLAY_FILE=match.json` in `.env`, restart, open `/?match=replay`.
`REPLAY_SECONDS` sets the pace (default 3). It resumes after a restart. Use a fresh database when changing files.
