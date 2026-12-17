# Changelog

Release notes per version. The GitHub Release of each tag shows its section, followed by
the commits since the previous tag and the issues of the milestone named like the tag.

## v1.0.0

The first release under the DataGEMS release process (#3): SemVer from `v1.0.0`, one
milestone per release, notes per version. It addresses the November 2026 QA issues.

### Breaking changes

- **`dg_user` is required for user callers (#4).** The legacy realm role `user` no longer
  stands in for it. Accepted roles: `dg_user`, `dg_admin`, `dg_system`,
  `dg_dataset-curator`. A token with none of them gets `403 AUTH_ROLE_REQUIRED`.
  Dataset context grants are not checked: the endpoint reads no dataset's data or
  metadata.
- **Authentication is on by default.** `ENABLE_AUTH` now defaults to `true`;
  `ENABLE_AUTH=false` is for local runs only and logs a warning at startup.
- **`OIDC_ISSUER` has no default** (it was the dev realm). With authentication on, the
  service does not start without it. The dev and prod deployments already set it.

### Added

- **Common DataGEMS error format (#5).** Every `4XX` and `5XX` response has a JSON body
  with `source` (`dg-intent-disambiguation`), `code`, `visibility`, `message`, optional
  `context`, `correlationId` and `causes`. This includes validation errors (field errors
  in `context.errors`), unknown routes, wrong methods, authentication failures and
  unhandled errors. The codes are listed on the documentation's *Status & Error Codes*
  page. `detail`, the body from before, is kept, so existing callers do not break.
  Unhandled errors answer `500 INTERNAL_ERROR` with a generic message; their details
  are logged under the `correlationId`.
- **Release in the health check.** `/monitoring/health-check` and `/` report `version`,
  the image's release tag (e.g. `v1.0.0`), and the health check also reports `commit`.
- **Release workflow.** A tag runs the tests before the image is built, then publishes
  the GitHub Release from this file, the commits and the milestone.
- **Contact line** on the documentation's home page (#1).

### Changed

- `/monitoring/health-check` no longer returns SCAYLE's error text when SCAYLE is
  unreachable; the cause is logged instead.
- OpenAPI and documentation examples use a placeholder dataset id instead of a real
  dataset's id (#2).

### Requires

- dg-app-api `v2.0.0` or later, to forward the error objects to the UI. Older Gateways
  keep working: the status codes are unchanged.
- The DataGEMS AAI must keep adding the `dg-intent-disambiguation` audience to the tokens
  the Gateway exchanges for this service (unchanged).

## v0.3.0 (16/11/2026)

### Changed

- **Prompt `v3` is the default.** Maths questions that the MathE learning material
  answers (worked examples, definitions, step-by-step solutions) are `question`; prompt
  `v2` marked them `out_of_scope`. Logistics (last-mile delivery) is named among the
  hosted domains.
- The regression set grows to 151 inputs (11 maths cases, 5 new `out_of_scope`
  negatives); the benchmark results for v2 and v3 are on the *Evaluation* page.

`PROMPT_VERSION=v2` restores the previous behaviour.

## v0.2.0 (02/11/2026)

### Changed

- **Callers are authorised by realm role instead of by client id.** A token needs `user`
  or `dg_user`, or one of `dg_admin`, `dg_system`, `dg_dataset-curator`; otherwise
  `403`. `ALLOWED_CLIENTS` is removed.
- **The audience is checked by default.** `OIDC_AUDIENCE` defaults to
  `dg-intent-disambiguation`; an empty value skips the check.

## v0.1.1 (02/11/2026)

### Changed

- **Prompt `v2`:** the model no longer writes a `reason`, which made answers about 100 ms
  faster at the median and 430 ms at the 95th percentile with the same accuracy. The
  response no longer has a `reason` field.
- Documentation site, benchmark of 876 inputs and evaluation results.

## v0.1.0 (02/11/2026)

First release: `POST /api/v1/intent` classifies the text typed in the home-page search
box as `dataset_search`, `question`, `ambiguous` or `out_of_scope` and returns an English
`search_query`, using a SCAYLE-hosted LLM. LLM failures degrade to `ambiguous`.
