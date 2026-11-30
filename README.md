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
- **CI** (`.github/workflows/`):
  - `ci.yml` releases: it lints, tests and builds the image, then renders the production programme, checks the site and deploys it. Pushes to master release; pull requests are checked only;
  - `update.yml` updates the programme daily, files problems with sources in one issue, then releases through `ci.yml`. Updates and deploys share one queue;
  - `newsletter.yml` sends Thursday editions; `newsletter-test.yml` sends one test.
- **Secrets:** `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `TMDB_ACCESS_TOKEN`, `FLY_API_TOKEN`, `POSTHOG_PERSONAL_API_KEY`. **Variables:** `R2_BUCKET`, `R2_JURISDICTION`, `POSTHOG_PROJECT_TOKEN`, `POSTHOG_PROJECT_ID`, `POSTHOG_NEWSLETTER_WORKFLOW`, `POSTHOG_NEWSLETTER_TEST_WORKFLOW`, `NEWSLETTER_ENABLED`.

### Build traces

The production Update and Render steps export OTLP/HTTP spans to EU PostHog using the existing
`POSTHOG_PROJECT_TOKEN` variable. In PostHog's **Tracing** view, filter for `allabiografer-build`.
When export is enabled, the build samples 100% of spans. The production traces are named
`Update programme data` and `Render site`. The daily update and its release render share the
`ci.run.id` and `ci.run.attempt` attributes. The stored provenance graph and `.#trace` are unchanged.

Local runs don't export unless `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` is set. To send a local run
to the same PostHog project, set it to `https://eu.i.posthog.com/i/v1/traces` and set
`OTEL_EXPORTER_OTLP_TRACES_HEADERS` to `Authorization=Bearer <project token>` before running
`nix run .#run`. Use the project token, not a personal API key.
