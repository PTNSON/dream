# Full-stack Docker startup — 2026-11-06

## Packaging

Compared a reference Compose and Dockerfile: that reference builds its frontend into
the Go application image and starts the app after PostgreSQL is healthy. Dream has
a Next.js server-side API bridge, so it packages a standalone Next.js web image
alongside its Python API image rather than exporting static HTML.

`docker compose up -d --build` starts PostgreSQL, a one-shot credential bootstrap,
the Python API and the production web server. The optional CLI is behind the `cli`
profile. There is no bundled Juice Shop service. Existing external lab containers
are not stopped, removed or attached to another network by these changes.

API waits for PostgreSQL health and successful bootstrap; web waits for API health,
using Compose's [startup dependency conditions](https://docs.docker.com/compose/how-tos/startup-order/).
Next.js uses [standalone output](https://nextjs.org/docs/app/api-reference/config/next-config-js/output),
with `public` and `.next/static` copied into the runtime image.

Bootstrap creates one persistent random API token. API and web load it at startup
unless `DREAM_API_TOKEN` explicitly overrides it. The shared volume is read-only in
both servers; web runs as UID 1000. The token never passes through a `NEXT_PUBLIC_*`
variable. Backend `.runtime/`, virtualenvs and local frontend environment files are
excluded from build contexts. Provider keys are runtime configuration; they are
not needed to open Dashboard/Tasks.

The launch scripts start this production stack and wait for healthchecks; they no
longer install or run Node.js on the host. Source is copied at build time, while
reports/work/proxy folders and database remain persistent. `run.md` explains
provider configuration and separate target networking.

## Verification

Tested on WSL Debian Docker Engine 29.9.2 / Compose 5.6.1, using isolated project
`dream-package-check`, fresh named volumes, no provider keys or explicit API token,
and alternate host ports 8390/8010. Existing Windows services on 8386/8000/5432 and
the user's external `juice-lab` container were kept separate.

- Both images build successfully, including Next.js 15.5.28 production and its
  TypeScript/build checks. All three long-running services become healthy.
- Five credential tests pass on Windows Python and inside the Linux API container:
  initial creation/restart persistence, concurrent creation, explicit override,
  empty-file failure and unchanged optional CLI behavior.
- Compose CLI validates configuration. Parsed configuration verifies service
  selection, CLI profile, dependencies, internal web/API URL and absence of a lab
  image. Optional CLI `--help` exits successfully.
- Production `/`, `/tasks`, `/api/tasks` and `/api/overview` return 200. A draft-only
  POST through the BFF returns 201; direct management API without a token returns
  401, and a cross-origin BFF write returns 403.
- Playwright displays the draft in production Tasks with no page errors. Browser
  assets do not contain the generated token. The web process runs as UID 1000 and
  cannot write the shared credential volume.
- `down` followed by `up --wait` preserves the token fingerprint and draft in the
  database. Only the isolated project's resources are removed after verification.

No agent, model call, probe, report or retest was started. This verifies packaging,
authentication, UI/API connectivity and persistence, not an agent benchmark.
The real local `.env` was neither copied into the test checkout nor modified.
