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

- **Store:** the Cloudflare R2 bucket `allabiografer-store` (EU jurisdiction). Commands open it only with `--production`, as Spindle does; otherwise they use `data/allabiografer`, which `nix run .#pull` fills from it.
- **Server:** a Nix-built OpenResty image (`deploy/`) serving `/srv/www` and the newsletter API; Fly app `allabiografer-se`.
- **Spindle** (`.tangled/workflows/`): `ci.yml` checks pull requests and manual runs. `deploy.yml` checks pushes to master, renders the production programme, checks the site and deploys. `updates.yml` also updates the programme at 00:13 Stockholm time daily. Source failures with a usable programme still release. Both production jobs require `PRODUCTION_ENABLED=true`.
- **Newsletter:** `.github/workflows/newsletter.yml` still owns the Thursday 01:29 Stockholm schedule. Spindle’s `newsletter.yml` is manual only and requires `NEWSLETTER_ENABLED=true`. Set `email` for one subscriber or explicitly set `confirm=all`. Never publish subscriber previews as public artifacts.
- **Locks:** updates and deploys share `ci/production.lock` in R2; newsletter sends use `ci/newsletter.lock`. If a VM dies, check the pipeline ID stored in the object and remove it only after confirming that the owner has stopped. These locks do not cover GitHub Actions. Retire the corresponding GitHub jobs before enabling either switch.
- **Spindle secrets:** `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_JURISDICTION`, `TMDB_ACCESS_TOKEN`, `FLY_API_TOKEN`, `POSTHOG_PROJECT_TOKEN`. Manual newsletter sends additionally need `POSTHOG_PERSONAL_API_KEY`, `POSTHOG_PROJECT_ID`, `POSTHOG_NEWSLETTER_WORKFLOW`. Optional `GITHUB_ISSUES_TOKEN` (Issues: write on the GitHub mirror only) maintains one programme-problems issue; otherwise reports stay in the job log.

### Build traces and logs

The production Update and Render steps export OTLP/HTTP spans and structured logs to EU PostHog using the existing
`POSTHOG_PROJECT_TOKEN` variable. In PostHog's **Tracing** view, filter for `allabiografer-build`.
When export is enabled, the build samples 100% of spans. The production traces are named
`Update programme data` and `Render site`. The daily update and its release render share the
Spindle pipeline ID (`ci.run.id`). The stored provenance graph and `.#trace` are unchanged.

In **Logs**, filter for the same service, then use `build.mode` and `ci.run.id`
to narrow to a run. Records include trace and span IDs when tracing is enabled. Look for source
download and parse failures, retained screenings, TMDB fallbacks, pages rendered, and pruning
totals or skip reasons. Raw console output and exception messages are not sent to PostHog.

Local export is opt-in per signal. Before running `nix run .#run`, set
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to `https://eu.i.posthog.com/i/v1/traces` and/or
`OTEL_EXPORTER_OTLP_LOGS_ENDPOINT` to `https://eu.i.posthog.com/i/v1/logs`. Set the corresponding
`OTEL_EXPORTER_OTLP_TRACES_HEADERS` or `OTEL_EXPORTER_OTLP_LOGS_HEADERS` to
`Authorization=Bearer <project token>`. Use the project token, not a personal API key.
