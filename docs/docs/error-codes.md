# Status & Error Codes

This page documents the status codes returned by the Intent Disambiguation API, the
error object of failed requests, and how failures of the underlying LLM are reported.

## HTTP Status Codes

| Status Code | Description |
|---|---|
| 200 | OK. The input was classified. Also returned when the LLM failed: see [Degraded Answers](#degraded-answers). |
| 401 | Unauthorized. The token is missing, expired, wrongly signed, has the wrong issuer, or lacks the `dg-intent-disambiguation` audience. |
| 403 | Forbidden. The token is valid but has none of the realm roles `dg_user`, `dg_admin`, `dg_system`, `dg_dataset-curator`. |
| 404 | Not Found. No endpoint has this path. |
| 405 | Method Not Allowed. The endpoint exists but not for this HTTP method. |
| 422 | Unprocessable Entity. The request body failed validation: missing or blank `query`, `query` longer than 2000 characters, too many `history` items or `dataset_ids`, or a `dataset_ids` entry that is not a UUID. |
| 500 | Internal Server Error. An unexpected error occurred in the service. |
| 503 | Service Unavailable. The AAI signing keys could not be fetched, so the token could not be checked. Retry shortly. |

## Error Responses

Every `4XX` and `5XX` response has a JSON body in the common DataGEMS error format
([dg-feature-tracking#9](https://github.com/datagems-eosc/dg-feature-tracking/issues/9)):

```json
{
  "source": "dg-intent-disambiguation",
  "code": "VALIDATION_ERROR",
  "visibility": "user",
  "message": "The request is not valid.",
  "context": {
    "errors": [
      { "field": "query", "message": "Value error, query must not be blank" }
    ]
  },
  "correlationId": "4f0c2a7e-…",
  "causes": [],
  "detail": [
    { "type": "value_error", "loc": ["body", "query"], "msg": "Value error, query must not be blank", "input": "   " }
  ]
}
```

| Field | Meaning |
|---|---|
| `source` | Always `dg-intent-disambiguation`. |
| `code` | Stable error code, listed below. Codes are never renamed or reused, so callers may build logic on them. |
| `visibility` | `user`: the message is written for end users and the UI may show it as is. `system`: for integrators and operators; the UI shows a generic message. |
| `message` | Short description in English. |
| `context` | Optional structured details: the invalid fields (`errors`), the accepted roles (`roles`). |
| `correlationId` | The request's log id: the caller's `x-tracking-correlation` header, or a new id. Also returned in that response header. Quote it when reporting a problem. |
| `causes` | Always empty. The service calls no other DataGEMS service, and an LLM failure degrades the answer instead of failing the request. |
| `detail` | The body from before the common format, kept for existing callers: the message, or for `VALIDATION_ERROR` FastAPI's list of field errors. |

Error bodies never contain stack traces, exception text, hosts, paths or tokens. Those
go to the logs under the `correlationId`.

## Error Codes

| Code | Status | Visibility | Meaning | What the caller can do |
|---|---|---|---|---|
| `VALIDATION_ERROR` | 422 | user | The request body is not valid. `context.errors` lists the fields (`field`, `message`). | Fix the listed fields and send the request again. |
| `ROUTE_NOT_FOUND` | 404 | system | No endpoint has this path. | Check the path and the service's base URL. |
| `METHOD_NOT_ALLOWED` | 405 | system | The endpoint exists but not for this HTTP method. | Use the method the API reference gives. |
| `AUTH_TOKEN_MISSING` | 401 | system | No bearer token was sent. | Send an access token in the `Authorization: Bearer` header. |
| `AUTH_TOKEN_INVALID` | 401 | system | The token is malformed or expired, or its signature, issuer or audience is not valid. | Get a new token for this environment's realm, with the `dg-intent-disambiguation` audience. |
| `AUTH_ROLE_REQUIRED` | 403 | user | The token is valid but has none of the accepted realm roles. `context.roles` lists them. | Ask a DataGEMS administrator for the `dg_user` role. |
| `AUTH_UNAVAILABLE` | 503 | system | The identity provider's signing keys cannot be fetched, so the token cannot be checked. | Retry shortly. |
| `INTERNAL_ERROR` | 500 | system | An unexpected error. Its details are in the logs. | Retry; if it persists, report it with the `correlationId`. |
| `HTTP_ERROR` | any | system | Any other error status not covered by a code above (the response's own status applies). | Read the message. |

## Degraded Answers

The intent endpoint never turns an LLM problem into an error status. When the SCAYLE API
cannot be reached, times out, rejects the request, or returns an empty or invalid answer,
the response is `200` with:

| Field | Value |
|---|---|
| `intent` | `ambiguous` |
| `confidence` | `0.0` |
| `degraded` | `true` |
| `search_query` | the raw input |

Callers handle it like any `ambiguous` answer: ask the user whether they want datasets or
an answer. The cause is logged as a warning (`Intent model unavailable, falling back to
ambiguous`), and `/monitoring/health-check` shows whether SCAYLE is reachable.

## Health Status Values

| Value | Endpoint | Meaning |
|---|---|---|
| `ready` | `/monitoring/ready` | The process serves requests. |
| `healthy` | `/monitoring/health-check` | SCAYLE is reachable and the configured model is listed. |
| `degraded` | `/monitoring/health-check` | SCAYLE is unreachable, or the configured model is not listed (model ids are case sensitive and get renamed). The `scayle.message` field says which; the cause is in the service log. |

`/monitoring/health-check` also reports `version`, the release tag the running image was
built from (e.g. `v1.0.0`), and `commit`.
