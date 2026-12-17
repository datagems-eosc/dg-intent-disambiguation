# Maintenance

This document provides guidance on checking the health of the Intent Disambiguation
service and on the routine tasks that keep it working.

## Health Checks

### Liveness and Readiness Probes

Both probes are pure HTTP and do **not** depend on SCAYLE, so an LLM outage never takes
the pod out of the Service; the intent endpoint answers with degraded results instead.

```bash
curl -X GET "https://{host}/dg-intent-disambiguation/"
curl -X GET "https://{host}/dg-intent-disambiguation/monitoring/ready"
```

Expected responses:

```json
{"service": "dg-intent-disambiguation", "version": "0.3.0"}
{"status": "ready"}
```

### Dependency Health Check

Reports whether SCAYLE is reachable and the configured model is listed. It is purely
diagnostic: it **always** returns HTTP 200 from a live pod and reports problems in the
body.

```bash
curl -X GET "https://{host}/dg-intent-disambiguation/monitoring/health-check"
```

Expected response:

```json
{
  "status": "healthy",
  "version": "0.3.0",
  "scayle": {"status": "healthy", "model": "qwen3.8-flash-next", "model_available": true}
}
```

When SCAYLE is unreachable, or the model is no longer listed, `status` becomes `degraded`
and `scayle.message` explains why.

## Routine Tasks

### The Model Was Renamed or Removed

SCAYLE model ids are case sensitive and are renamed from time to time. When
`/monitoring/health-check` reports `model_available: false`, every answer is degraded.
List the available models, pick the replacement, set `INTENT_MODEL` in the ConfigMap and
restart the deployment. Run the evaluation with `--model <id>` before switching to a
different model family.

### Degraded Answers

Count the `Intent model unavailable, falling back to ambiguous` warnings in the logs. Their
`error` field shows the cause: connection errors (SCAYLE or the VPN route down),
`HTTP 401` after renewal (credentials changed in Vault), or `finish_reason=length` (the
token budget is too small, usually because thinking was switched on).

### Changing the Prompt

Add a new prompt version, compare it with the current one on the regression set and the
benchmark, and switch with `PROMPT_VERSION`. See
[Intent Classification](intent-classification.md#changing-the-prompt) and
[Evaluation](evaluation.md).

### Calls Rejected with 401 or 403

A `Token rejected` warning with code `AUTH_TOKEN_INVALID` usually means the token does not carry the
`dg-intent-disambiguation` audience (an AAI configuration issue) or has expired. A
`Caller missing a required role` warning (403) lists the roles the token had. See
[Security](security.md#authentication).

## Releases

Releases follow the DataGEMS release process
([dg-feature-tracking#7](https://github.com/datagems-eosc/dg-feature-tracking/issues/7)):
SemVer tags `vMAJOR.MINOR.PATCH` on `main`, one milestone per release, release notes per
version, and deployment only through the deployment repositories.

1. Issues for the next release go to the open `vNext` milestone. Label breaking changes
   `breaking-change`.
2. Pick the version from the milestone's content (breaking: MAJOR, feature: MINOR,
   fixes only: PATCH) and rename the milestone from `vNext` to it, e.g. `v1.1.0`.
3. Bump `version` in `pyproject.toml` and `intent_disambiguation/__init__.py`, run
   `uv lock`, and add a `## v1.1.0` section to `CHANGELOG.md`: what changed, breaking
   changes, and the versions of other components the release needs.
   `scripts/release_notes.sh HEAD` previews the notes.
4. Push the tag `v1.1.0` on `main`. The Docker publish workflow runs the tests, builds
   `ghcr.io/datagems-eosc/dg-intent-disambiguation:v1.1.0` and publishes the GitHub
   Release: the `CHANGELOG.md` section, the commits since the previous tag and the
   milestone's closed issues.
5. Close the milestone and open a new `vNext`.
6. Change the image tag in `dg-intent-disambiguation-deployment-dev` and apply it.
   Production moves only with a platform release.
7. Publish the documentation for the new version with the Deploy Docs workflow.

## Security Scans

The repository offers on-demand GitHub Actions workflows, started from the Actions tab:

| Workflow | What it does |
|---|---|
| CodeQL Scan (On-Demand) | Static analysis of the Python code and the workflow files |
| Vulnerability Scan (On-Demand) | Trivy scan of the Dockerfile configuration and of a published image tag (critical and high findings) |
| Code Metrics (On-Demand) | Maintainability index, cyclomatic complexity and lines of code with radon |

Each uploads its report as a workflow artifact (CodeQL results go to the repository's
Security tab).
