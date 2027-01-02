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

- **Store:** Cloudflare R2, EU jurisdiction. Only `--production` selects the bucket.
- **CI:** [Tangled](https://tangled.org/galaiko.rocks/allabiografer.se) is the source of truth. Spindle tests master and pull requests, mirrors pushes to GitHub and handles deployments. Deployments require passing checks and a completed programme update since the last 00:13 Stockholm cutoff. They run on master pushes and at 00:43, 01:43 and 02:43. Scheduled retries skip a revision and programme already deployed.
- **Daily update:** [GitHub Actions](https://github.com/ngalaiko/allabiografer.se/actions/workflows/update.yml) at 00:13 Stockholm time or by manual dispatch on master. The mirror must match Tangled master and pass Spindle checks. Source downloads share a time budget; failures retain previous listings and are reported in the update log. [Pruning](https://github.com/ngalaiko/allabiografer.se/actions/workflows/prune.yml) runs separately on GitHub at 03:13 after a clean update.
- **Newsletter:** Thursday at 01:29 Stockholm time. Manual delivery requires an explicit `email` or `confirm=all`. No subscriber previews are uploaded.
- **Concurrency:** production jobs share a conditional R2 lock. Abandoned locks expire one minute after the job timeout (60 minutes for prune, 15 minutes otherwise). Only current master may run production jobs.
- **GitHub Actions:** secrets `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `TMDB_ACCESS_TOKEN`; variables `R2_BUCKET`, `R2_JURISDICTION`, `POSTHOG_PROJECT_TOKEN`.
- **Spindle secrets:** `GITHUB_MIRROR_KEY_B64`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_JURISDICTION`, `TMDB_ACCESS_TOKEN`, `FLY_API_TOKEN`, `POSTHOG_PROJECT_TOKEN`, `POSTHOG_PERSONAL_API_KEY`, `POSTHOG_PROJECT_ID`, `POSTHOG_NEWSLETTER_WORKFLOW`.

### Build traces and logs

The production Update and Render steps export OTLP/HTTP spans and structured logs to EU PostHog using the existing
`POSTHOG_PROJECT_TOKEN` variable. In PostHog's **Tracing** view, filter for `allabiografer-build`.
When export is enabled, the build samples 100% of spans. The production traces are named
`Update programme data` and `Render site`. Each run records its Spindle pipeline ID or `github-<run_id>-<attempt>` in `ci.run.id`. The stored provenance graph and `.#trace` are unchanged.

In **Logs**, filter for the same service, then use `build.mode` and `ci.run.id`
to narrow to a run. Records include trace and span IDs when tracing is enabled. Look for source
download and parse failures, retained screenings, TMDB fallbacks, pages rendered, and pruning
totals or skip reasons. Raw console output and exception messages are not sent to PostHog.

Local export is opt-in per signal. Before running `nix run .#run`, set
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to `https://eu.i.posthog.com/i/v1/traces` and/or
`OTEL_EXPORTER_OTLP_LOGS_ENDPOINT` to `https://eu.i.posthog.com/i/v1/logs`. Set the corresponding
`OTEL_EXPORTER_OTLP_TRACES_HEADERS` or `OTEL_EXPORTER_OTLP_LOGS_HEADERS` to
`Authorization=Bearer <project token>`. Use the project token, not a personal API key.
