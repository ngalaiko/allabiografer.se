# allabiografer.se

Cinema programmes across Sweden.
Inspired by [allekinos.de](https://allekinos.de/) by [Nikita Tonsky](https://tonsky.me/).

Tools come from Nix; Python dependencies from `uv.lock`.

```sh
nix run .#pull      # copy the production store into data/allabiografer
nix run .#run       # update the programme in data/allabiografer and render it (--production: the R2 store)
nix run .#serve     # serve data/allabiografer/www on :8000
nix run .#trace     # draw the newest run, a step (--step) or a film's sources (--film) as SVG; --open shows it
nix run .#fixture   # save, update or diff an adapter's test pages
nix run .#check-site # check the rendered site: published pages resolve, redirects land, links lead somewhere
nix run .#newsletter # prepare (or --send) the weekly city editions
nix run .#nginx     # the production server on data/allabiografer/www, :8080
nix run .#deploy    # push the image with the rendered site to Fly (FLY_API_TOKEN)
nix run .#test
nix run .#lint
nix run .#format
nix develop         # shell with uv, Python and Node
```

See [data/allabiografer/README.md](data/allabiografer/README.md) for the registry, pipeline and website, and
[src/allabiografer/sources/README.md](src/allabiografer/sources/README.md) to add or change a source
(agents: the `cinema-source` skill in `.agents/skills/`).

## Production

- **Store:** the Cloudflare R2 bucket `allabiografer-store` (EU jurisdiction). Commands open it only with `--production`, as GitHub Actions does; otherwise they use `data/allabiografer`, which `nix run .#pull` fills from it.
- **Server:** a Nix-built OpenResty image (`deploy/`) serving `/srv/www` and the newsletter API; Fly app `allabiografer-se`.
- **CI:** [Tangled](https://tangled.org/galaiko.rocks/allabiografer.se) is canonical. Spindle lints, tests and builds the server image on pull requests and before mirroring master. Only `GITHUB_MIRROR_KEY_B64` is stored in Spindle.
- **Production** (`.github/workflows/`):
  - `ci.yml` renders the production programme, checks the site and deploys on mirrored master pushes. Production exceeds the hosted Spindle time limit;
  - `update.yml` updates the programme daily, files problems with sources in one issue, then releases through `ci.yml`. Updates and deploys share one queue;
  - `newsletter.yml` is scheduled for Thursdays when `NEWSLETTER_ENABLED` is true. Scheduled runs use the Stockholm Thursday on or before the original GitHub run creation date, even when the job runs later. Manual runs send to all subscribers by default; set `email` to send only that subscriber's city editions.
- **Secrets:** `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `TMDB_ACCESS_TOKEN`, `FLY_API_TOKEN`, `POSTHOG_PERSONAL_API_KEY`. **Variables:** `R2_BUCKET`, `R2_JURISDICTION`, `POSTHOG_PROJECT_TOKEN`, `POSTHOG_PROJECT_ID`, `POSTHOG_NEWSLETTER_WORKFLOW`, `POSTHOG_NEWSLETTER_TEST_WORKFLOW`, `NEWSLETTER_ENABLED`.

### Build traces and logs

The production Update and Render steps export OTLP/HTTP spans and structured logs to EU PostHog using the existing
`POSTHOG_PROJECT_TOKEN` variable. In PostHog's **Tracing** view, filter for `allabiografer-build`.
When export is enabled, the build samples 100% of spans. The production traces are named
`Update programme data` and `Render site`. The daily update and its release render share the
`ci.run.id` and `ci.run.attempt` attributes. The stored provenance graph and `.#trace` are unchanged.

In **Logs**, filter for the same service, then use `build.mode`, `ci.run.id`, and `ci.run.attempt`
to narrow to a run. Records include trace and span IDs when tracing is enabled. Look for source
download and parse failures, retained screenings, TMDB fallbacks, pages rendered, and pruning
totals or skip reasons. Raw console output and exception messages are not sent to PostHog.

Local export is opt-in per signal. Before running `nix run .#run`, set
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to `https://eu.i.posthog.com/i/v1/traces` and/or
`OTEL_EXPORTER_OTLP_LOGS_ENDPOINT` to `https://eu.i.posthog.com/i/v1/logs`. Set the corresponding
`OTEL_EXPORTER_OTLP_TRACES_HEADERS` or `OTEL_EXPORTER_OTLP_LOGS_HEADERS` to
`Authorization=Bearer <project token>`. Use the project token, not a personal API key.
