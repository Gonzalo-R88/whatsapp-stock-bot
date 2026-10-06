# AGENTS.md

WhatsApp inventory bot ("Stocky"): FastAPI webhook (Twilio) -> Gemini extracts product/qty from text or photo -> raw SQL to PostgreSQL (Supabase) via SQLAlchemy -> TwiML reply.

## Commands (run from repo root)

```bash
source ~/.venvs/stocky/bin/activate  # WSL: venv lives in home, see below
uvicorn app.main:app --reload        # dev server, uses app.main:app
alembic upgrade head                 # migrations
python -m pytest                     # full suite
python -m pytest tests/test_bot.py::test_consultar_inventario   # single test
```

No lint/typecheck/formatter config exists. Don't invent one.

### WSL setup

- Active repo lives at `~/projects/stocky` (Linux filesystem). Do **not** work from `/mnt/d` (9p mount without `metadata`): `chmod` is denied there, which breaks both `git init` and `python -m venv`. The original `D:` copy is only a backup.
- Working venv is at `~/.venvs/stocky` (kept out of the repo on purpose). Activate with `source ~/.venvs/stocky/bin/activate`; recreate/install with `python3 -m venv ~/.venvs/stocky && ~/.venvs/stocky/bin/pip install -r requirements.txt`.
- Use `python -m pytest`, not bare `pytest`: `tests/` has no `__init__.py`, so bare `pytest` doesn't put the repo root on `sys.path` and fails with `ModuleNotFoundError: app`.

## Config / env gotchas

- Settings are read **at import time** through `get_settings()` (`@lru_cache`, `load_dotenv()` in `app/config.py`). Env vars must be set **before** importing `app.*`; restart the process to pick up `.env` changes.
- `app/database.py` raises at import if `DATABASE_URL` is unset. `tests/conftest.py` sets dummy env vars before importing the app — preserve that ordering if you touch imports.
- `.env.example` documents the required vars; `.env` holds real secrets and is gitignored. Never print, copy, or commit `.env`.
- Supabase URLs must pass `?sslmode=require`. Do **not** use `?pgbouncer=true`: that's a Prisma/other-driver param and psycopg2 rejects it with `invalid dsn: invalid connection option "pgbouncer"`.
- Migrations use `DIRECT_URL` (session pooler 5432) when present; fall back to `DATABASE_URL`. But **from this WSL machine only the transaction pooler (6543) is reachable** — 5432 and `db.<ref>.supabase.co` time out (the latter resolves IPv6-only). If `alembic upgrade head` can't connect, apply the DDL over the 6543 URL and then `DIRECT_URL=<6543-url> alembic stamp head`.

## Architecture

- `app/main.py:41` is the FastAPI app; only routes are `/`, `/healthz`, POST `/webhook`.
- `app/bot.py:301` `handle_incoming_message` is the core flow: store lookup -> idempotency -> Gemini -> stock update -> reply.
- Gemini returns a JSON **action** (`accion`), not prose: `ACTUALIZAR`, `LOTE`, `CONSULTAR`, `RECHAZAR`, `SALUDO`, `AYUDA`, `IGNORAR`, `ERROR`. Adding an action means editing both prompts (`PROMPT_TEXTO`, `PROMPT_IMAGEN`) and the dispatch loop in the handler; unknown actions fall back to `MSG_IGNORAR`. `CONSULTAR` may carry `"producto"` to filter one item (LIKE on `name_normalized`); without it, lists everything.
- Models in `app/models.py` only drive `Base.metadata` (test table creation + Alembic). Runtime DB access is **raw SQL via `text()`**, so schema changes need both a model edit and an Alembic migration.
- Idempotency: `processed_messages` keyed by `MessageSid`; a duplicate returns `""`, which `main.py` turns into an empty `<Response/>` (200) so Twilio stops retrying. Do not "fix" this by replying.
- Twilio signature validation is on by default; set `TWILIO_VALIDATE_SIGNATURE=false` for local/ngrok testing only.
- Gemini model is lazily initialized (`get_model()`), so importing without a key is safe; tests monkeypatch `analyze_text_with_gemini` / `analyze_image_with_gemini` instead of hitting the API.
- Model comes from `GEMINI_MODEL` (default `gemini-flash-lite-latest`); switching is `.env`-only. The pinned SDK `google-generativeai==0.8.3` is deprecated (EOL 30/11/2025) and cannot pass `thinking_config`, so 2.5 Flash's default "thinking" can't be disabled here. 2.5 Flash intermittently 504s or exceeds Twilio's ~15s timeout; flash-lite answers in <1s warm (worst seen ~6s). `get_model().list_models()` shows the real catalog.
- Gemini calls go through `_generate_content`, which splits `GEMINI_TIMEOUT_SECONDS` (default 12) into 2 attempts with a shared deadline, so a cold-start 504 gets one retry without passing Twilio's ~15s limit. On final failure the action is `ERROR` -> `MSG_ERROR`.
- Media routing lives in `handle_incoming_message` (`media_url` + `media_type`): `image/*` -> `analyze_image_with_gemini`, `audio/*` -> `analyze_audio_with_gemini` (Gemini native audio, needs `gemini-flash-lite-latest`; `gemini-2.5-flash` 504s), anything else -> `MSG_MEDIA_NO_SOPORTADO`. `MediaContentType0` comes from Twilio; if absent it's treated as an image.
- The webhook runs `handle_incoming_message` via `run_in_threadpool` so the event loop isn't blocked; keep that. Stock/store/idempotency writes are atomic (`UPDATE ... WHERE stock + delta >= 0`, `INSERT ... ON CONFLICT DO NOTHING`) to survive concurrent messages and Twilio retries. Postgres is the real target; tests use SQLite, which supports the same `ON CONFLICT` / `RETURNING` syntax.
- The dev server is often run manually as `uvicorn app.main:app --host 127.0.0.1 --port 8000` **without `--reload`**, so code edits need a manual restart. ngrok forwards to port 8000; the Twilio sandbox webhook must point at the current ngrok URL + `/webhook`.

## Git

- No `user.name` / `user.email` is configured in this repo, so a bare `git commit` fails. Sign with the GitHub noreply identity: `git -c user.name='Gonzalo Martinez' -c user.email='254902169+Gonzalo-R88@users.noreply.github.com' commit ...`.

## Conventions

- Python comments, prompts, and all user-facing reply strings are **Spanish (Argentine, voseo)**. Match existing messages; `.py` strings avoid accents.
- Planned work is migrating Twilio -> Meta Cloud API (inbound webhook + outbound send); expect to touch `app/main.py` and `app/bot.py`.
