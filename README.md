# Validate e-invoice (GitHub Action)

[Deutsch](README.de.md)

Validates ZUGFeRD, Factur-X and XRechnung files (EN 16931, XML or PDF with embedded XML) in your workflow. Useful if
you generate e-invoices yourself, e.g. with horstoeko/zugferd, Mustang, node-zugferd or drafthorse, and want every
change checked against the official rules.

Each file is sent to the public API of E-Rechnungsfreund (`POST /api/v1/validate/`). The step writes a job summary with one
table per file: rule ID (linked to the rule page with explanation), severity and message. Findings also appear as
annotations on the file. Messages are the original texts of the validators; for the German XRechnung rules (e.g.
`BR-DE-…`) they are in German.

## Usage

```yaml
name: Validate e-invoices

on:
  push:
  pull_request:

permissions:
  contents: read

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      # Optional: generate the invoices first, e.g. with the tests of your ZUGFeRD library.
      - uses: e-rechnungsfreund/validate-e-invoice-action@v1
        with:
          files: |
            invoices/**/*.xml
            invoices/**/*.pdf
          api-key: ${{ secrets.E_INVOICE_API_KEY }}
          fail-on: error
```

1. Create an API key in your account at [www.e-rechnungsfreund.de](https://www.e-rechnungsfreund.de/en/?mtm_campaign=entwickler-github-action) (account with API
   access). For CI, a test key (prefix `erf_test_`) is enough: test validations do not count towards the plan's quota,
   but have their own daily limit.
2. Store the key as repository secret `E_INVOICE_API_KEY` (Settings > Secrets and variables > Actions). Never write
   the key into the workflow file.
3. Add the workflow above as `.github/workflows/validate-e-invoices.yml`.

Pull requests from forks get no secrets; the step then stops with "Input 'api-key' is empty".

## Inputs

| Input | Required | Default | Meaning |
|---|---|---|---|
| `files` | yes | – | Path or glob relative to the workspace, one per line; `**` includes subfolders |
| `api-key` | yes | – | API key, always from a secret |
| `base-url` | no | `https://www.e-rechnungsfreund.de` | Address of the application |
| `fail-on` | no | `error` | `error`: fail if a file is invalid; `warning`: also fail on warnings |
| `timeout` | no | `120` | Seconds to wait for the result of one file (1–600) |
| `max-files` | no | `100` | Stop before sending anything if more files match (1–1000) |
| `language` | no | `en` | Language of the linked rule pages: `en` or `de` |

## Outputs

`files` (files sent), `invalid` (invalid or not checked), `errors` and `warnings` (number of findings).

## Result and exit code

| Situation | Step |
|---|---|
| All files valid (or only warnings with `fail-on: error`) | passes |
| A file is invalid, or has warnings with `fail-on: warning` | fails |
| A file could not be checked (timeout, not an invoice, server error) | fails, reason in the summary |
| API key rejected, no API access, monthly quota or daily test limit used up | stops at once without sending further files, clear message in the summary |

If the API answers with a rate limit, the action waits once (up to 60 seconds, as given by `Retry-After`) and tries
the file again.

Every file sent counts as one validation of your account (live key) or towards the daily test limit (test key), unless the decisive validator could not check the file and there is no overall result (up to a daily limit per account).
`max-files` protects against a pattern that matches far more files than intended.

## Requirements

Made for GitHub-hosted Linux runners (`ubuntu-latest`). Uses the preinstalled Python 3 (3.8 or newer), standard
library only, nothing is installed. Other runners need `bash` and Python 3.8 or newer as `python` or `python3` in the
`PATH`. Windows runners are not supported.

## Data

The files are sent to the application at `base-url` for validation. What happens with uploaded files is described in
the [privacy policy](https://www.e-rechnungsfreund.de/en/privacy/?mtm_campaign=entwickler-github-action). The
[terms and conditions](https://www.e-rechnungsfreund.de/en/terms-and-conditions/?mtm_campaign=entwickler-github-action) apply to
the use of the API.

## License

MIT, see [LICENSE.md](LICENSE.md).
