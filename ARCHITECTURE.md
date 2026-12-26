# Krikbuzz Live: Architecture

A real-time cricket match centre built with FastAPI, PostgreSQL and plain JavaScript.

## Overview

```mermaid
flowchart LR
  C[Web client] -- REST --> A[FastAPI app]
  A -- WebSocket /ws --> C
  S[Ball sources: simulator, replay, live] --> A
  A --> DB[(PostgreSQL)]
  DB -- NOTIFY live --> A
  A --> L[LLM API]
```

## Components

| File | Responsibility |
|---|---|
| `app/main.py` | REST API, auth, WebSocket hub, simulator loop, scoring |
| `app/logic.py` | Ball simulation and prediction points |
| `app/ai.py` | Commentary, question classification, moderation |
| `app/live.py` | Sportmonks polling and shared storing of external balls |
| `app/replay.py` | Cricsheet file replay |
| `app/schema.sql` | Tables and indexes |
| `static/index.html` | Mobile-first client |

## Data model

| Table | Key | Purpose |
|---|---|---|
| `users` | `id`, unique `email` | Password hash and role (`fan`, `admin`) |
| `matches` | `id` | Last `seq` and current state |
| `balls` | `match_id, seq` | One JSON record per delivery |
| `predictions` | `user_id, match_id, innings, over_no` | One prediction per fan per over |
| `chat` | `id` | Messages and moderation result |

Matches: `demo` (simulated, loops forever), `replay` and `live` (optional).

## Ball flow

1. Lock the match row.
2. Insert the ball with the next `seq` and update the match state.
3. If the over is complete, score its predictions.
4. Call `pg_notify`. PostgreSQL delivers it after commit.
5. Each app instance puts the ball on its clients' queues.
6. Commentary is generated afterwards and sent as a separate message, so the LLM never delays a ball.

A PostgreSQL advisory lock lets only one instance produce balls.

## Reconnect and replay

The client remembers the last `seq` it received. On reconnect, the server:

1. Subscribes the client to live messages.
2. Reads all balls with `seq > since` from the database.
3. Sends them, then drains the queue, skipping balls already sent.

A client whose queue reaches 500 messages is disconnected and catches up on reconnect.

## Predictions

- Only the over after the current one is open.
- The match row lock stops a prediction racing the first ball of that over.
- Scoring: 10 points for the right bucket (0-5, 6-10, 11+), 3 for an adjacent one.

## AI safeguards

- **Q&A:** the LLM only picks a question type. Code computes the answer from stored balls.
- **Commentary:** falls back to a template if the LLM fails or uses a digit not in the ball data. Spelled-out numbers are not checked.
- **Moderation:** a word list, then the LLM. If the LLM is unavailable, only the word list applies.

## Security

- Passwords hashed with bcrypt.
- JWT bearer tokens, valid for 24 hours. Roles are read from the database on each request.
- Chat limit: 5 messages per 10 seconds per user per match.
- The client renders user text with `textContent`.

## Scaling: what breaks first at 100,000 fans

1. WebSocket fan-out in each Python process (CPU and open connections).
2. Full replays from `since=0` on an endless match.
3. Database load from reconnect storms.

Next steps: add instances, page and cache replays, and use Redis pub/sub for fan-out.

## Known limitations

- Redis is not used. PostgreSQL `LISTEN/NOTIFY` shares events between instances.
- Live mode has not been tested against the real API, and feed delay weakens prediction locking.
- Live mode ignores corrections to earlier balls and super overs.
- Fan-out to 50 clients within 1 second has not been timed.
- Innings summary, push notifications, PWA and voice are not built.
