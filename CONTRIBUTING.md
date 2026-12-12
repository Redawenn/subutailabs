# Contributing to Subutai

Thanks for your interest in improving Subutai! The project is in an early, unfinished stage, so bug reports,
documentation fixes and focused pull requests are all very welcome.

## Getting set up

Follow [Getting started](README.md#getting-started) in the README to run the full stack locally. You need
Python 3.11, Node.js 20.9+, Docker, PostgreSQL, NATS (with JetStream) and a Clerk development instance.

## Before you open a pull request

1. **Open an issue first** for larger changes so the approach can be discussed before you invest time.
2. **Keep pull requests focused.** One logical change per pull request is much easier to review.
3. **Run the checks** described in [Running tests](README.md#running-tests):
   - the Python `unittest` suites for the parts you touched,
   - `npm run lint` in `Server1/frontend/web` for frontend changes.
4. **Add or update tests** when you change behavior.
5. **Never commit secrets or generated data**: `.env` files, anything under `artifacts/`, logs or model files.
   The `.gitignore` already covers them; please keep it that way.

## Architecture rules

Subutai is split into planes with strict boundaries. Please keep them intact:

| Module | May talk to | Must not |
|---|---|---|
| Frontend (`Server1/frontend/web`) | Backend HTTP API only | Use NATS, Postgres, Docker or the engine |
| Backend (`Server1/backend`) | Postgres, NATS | Start containers or call the engine directly |
| Worker (`Server2/worker`) | NATS, Postgres, Docker | Expose an HTTP API |
| Engine (`Server2/engine`) | Its own filesystem inputs/outputs | Use NATS, the API or Postgres |
| Shared contracts (`services/shared_contracts`) | Nothing (pure code) | Perform I/O or side effects |

- **PostgreSQL is the source of truth** for run and resource state. NATS carries only dispatch pointers and events.
- **Changes to `services/shared_contracts`** affect the backend, the worker and the engine. Check all three
  consumers when you change a model, compiler or hash.
- **API, NATS message, database schema or artifact layout changes** should be described in the pull request,
  including how existing data is affected.

## Frontend conventions

The `npm run lint` script enforces the frontend structure:

- Layered source tree: `src/app` (routes and layouts only), `src/features`, `src/entities`, `src/shared`.
- `features` must not import from `app`; `entities` must not import from `app` or `features`.
- Import other features through their public entry point (`@/features/<name>`), not their internal files.
- TypeScript files stay at or below 300 lines; split larger components and hooks.
- All HTTP calls go through the shared API client in `src/shared/lib/api.ts` or feature `api/` modules.

## Code style

- Python: follow the style of the surrounding code, use type hints, and keep functions small and explicit.
- Write code comments, docstrings, log/error messages and user-facing text in English.
- Prefer clear names over comments; explain *why* something is done when it is not obvious.

## Commit messages

Use short, imperative subject lines (for example `Add metrics source to rule-based strategies`) and explain the
reasoning in the body when the change is not trivial.

## License

By contributing, you agree that your contributions are licensed under the [Apache License 2.0](LICENSE), the
same license that covers the project.
