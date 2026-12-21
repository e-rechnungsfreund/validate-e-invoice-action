"""Validate e-invoices (ZUGFeRD, Factur-X, XRechnung) in a GitHub workflow.

Sends every file matching the `files` input to `POST /api/v1/validate/` and writes the result as a job
summary: one table per file with rule ID (linked to the rule page), severity and message. The exit code
follows the `fail-on` input. Python 3.8+ standard library only, no installation step.

Inputs come from the environment (set by action.yml): INPUT_FILES, INPUT_API_KEY, INPUT_BASE_URL,
INPUT_FAIL_ON, INPUT_TIMEOUT, INPUT_MAX_FILES, INPUT_LANGUAGE.

Exit codes: 0 = passed, 1 = findings at or above the threshold or a file could not be checked,
2 = configuration, API key, plan or quota problem (no further files are sent).
"""
import glob
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ENDPOINT = "/api/v1/validate/"
DEFAULT_TIMEOUT = 120
DEFAULT_MAX_FILES = 100
MAX_FILES_LIMIT = 1000
MAX_RETRY_AFTER = 60
MAX_MESSAGE_LENGTH = 300
FAIL_ON_VALUES = ("error", "warning")
LANGUAGES = ("de", "en")


class ConfigError(Exception):
    """Wrong input: stop before any file is sent."""


class FatalApiError(Exception):
    """Answer that applies to all files (key, plan, quota): stop, do not send further files."""


# --- Inputs -------------------------------------------------------------------------------------------------------

def read_config(env):
    api_key = (env.get("INPUT_API_KEY") or "").strip()
    if not api_key:
        raise ConfigError("Input 'api-key' is empty. Store the API key as a repository secret and pass it with "
                          "api-key: ${{ secrets.E_INVOICE_API_KEY }}.")
    base_url = (env.get("INPUT_BASE_URL") or "").strip().rstrip("/")
    if not base_url.startswith(("https://", "http://")):
        raise ConfigError(f"Input 'base-url' must start with https:// (got {base_url!r}).")
    fail_on = (env.get("INPUT_FAIL_ON") or "error").strip().lower()
    if fail_on not in FAIL_ON_VALUES:
        raise ConfigError(f"Input 'fail-on' must be 'error' or 'warning' (got {fail_on!r}).")
    language = (env.get("INPUT_LANGUAGE") or "en").strip().lower()
    if language not in LANGUAGES:
        raise ConfigError(f"Input 'language' must be 'de' or 'en' (got {language!r}).")
    timeout = _positive_int(env.get("INPUT_TIMEOUT"), DEFAULT_TIMEOUT, "timeout", 600)
    max_files = _positive_int(env.get("INPUT_MAX_FILES"), DEFAULT_MAX_FILES, "max-files", MAX_FILES_LIMIT)
    patterns = [line.strip() for line in (env.get("INPUT_FILES") or "").splitlines() if line.strip()]
    if not patterns:
        raise ConfigError("Input 'files' is empty. Give a path or glob, e.g. 'invoices/**/*.xml'.")
    return {"api_key": api_key, "base_url": base_url, "fail_on": fail_on, "language": language,
            "timeout": timeout, "max_files": max_files, "patterns": patterns}


def _positive_int(value, default, name, upper):
    if value is None or not str(value).strip():
        return default
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ConfigError(f"Input '{name}' must be a whole number (got {value!r}).") from None
    if not 1 <= number <= upper:
        raise ConfigError(f"Input '{name}' must be between 1 and {upper} (got {number}).")
    return number


def expand_files(patterns, root="."):
    """Files matching the patterns (one per line, `**` for subfolders), sorted, without duplicates."""
    found = []
    for pattern in patterns:
        for path in glob.glob(os.path.join(root, pattern), recursive=True):
            if os.path.isfile(path):
                relative = os.path.relpath(path, root).replace(os.sep, "/")
                if relative not in found:
                    found.append(relative)
    return sorted(found)


# --- API call -----------------------------------------------------------------------------------------------------

def encode_multipart(filename, content):
    boundary = uuid.uuid4().hex
    safe_name = os.path.basename(filename).replace('"', "_").replace("\r", "_").replace("\n", "_")
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="invoice_file"; filename="{safe_name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
    return body, f"multipart/form-data; boundary={boundary}"


def post_file(path, config, opener=urllib.request.urlopen):
    """``(status, headers, data)`` of ``POST validate/``; ``data`` is the JSON body or ``None``."""
    with open(path, "rb") as handle:
        content = handle.read()
    body, content_type = encode_multipart(path, content)
    request = urllib.request.Request(
        config["base_url"] + ENDPOINT, data=body, method="POST",
        headers={"Authorization": f"Api-Key {config['api_key']}", "Content-Type": content_type,
                 "Accept": "application/json", "Accept-Language": config["language"],
                 "User-Agent": "validate-e-invoice-action"})
    try:
        with opener(request, timeout=config["timeout"]) as response:
            return response.status, dict(response.headers), _json(response.read())
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), _json(error.read())


def _json(raw):
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return None


def _detail(data):
    if isinstance(data, dict):
        return str(data.get("detail") or data.get("title") or "").strip()
    return ""


def check_file(path, config, opener=urllib.request.urlopen, sleep=time.sleep):
    """Result of one file: ``{'file', 'status', 'findings', 'note', 'quota'}``.

    ``status``: ``valid``, ``warnings``, ``invalid`` or ``failed`` (not checked). Raises
    :class:`FatalApiError` for answers that apply to every file (key, plan, quota).
    """
    result = {"file": path, "status": "failed", "findings": [], "note": "", "quota": None}
    for attempt in (1, 2):
        try:
            status, headers, data = post_file(path, config, opener)
        except (socket.timeout, TimeoutError):
            result["note"] = f"No answer within {config['timeout']} s (input 'timeout')."
            return result
        except (urllib.error.URLError, OSError) as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                result["note"] = f"No answer within {config['timeout']} s (input 'timeout')."
                return result
            result["note"] = f"Connection to {config['base_url']} failed: {reason}"
            return result
        code = data.get("code") if isinstance(data, dict) else None
        if status == 401:
            raise FatalApiError("The API key was rejected (missing, invalid, expired or inactive). Check the secret "
                                "passed as 'api-key' and the key in your account.")
        if status == 402:
            raise FatalApiError("The monthly validation quota of your plan is used up. Validations are possible "
                                "again after the reset, or use a test key (prefix erf_test_).")
        if status == 403:
            raise FatalApiError("This account has no API access. " + _detail(data))
        if status == 429 and code == "test_mode_limit_reached":
            raise FatalApiError("The daily limit for test keys is reached. Try again tomorrow or use a live key.")
        if status == 429 and attempt == 1:
            wait = _retry_after(headers)
            if wait is not None:
                print(f"Rate limit reached, waiting {wait} s before retrying {path} ...", flush=True)
                sleep(wait)
                continue
        if status == 429:
            result["note"] = "Rate limit of the API exceeded; validate fewer files per run."
            return result
        if status == 200 and isinstance(data, dict):
            return _evaluate(result, data, config["base_url"])
        if status in (400, 413):
            result["note"] = _detail(data) or f"The file was rejected (HTTP {status})."
            if isinstance(data, dict) and data.get("validation_errors"):
                result["note"] += " " + "; ".join(
                    str(item.get("message", item)) if isinstance(item, dict) else str(item)
                    for item in data["validation_errors"])
            return result
        result["note"] = f"The API answered with HTTP {status}. " + _detail(data)
        return result
    return result


def _retry_after(headers):
    value = {key.lower(): val for key, val in headers.items()}.get("retry-after")
    try:
        seconds = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return seconds if 0 <= seconds <= MAX_RETRY_AFTER else None


def _evaluate(result, data, base_url):
    findings = []
    for item in data.get("findings") or []:
        if not isinstance(item, dict):
            continue
        rule_url = item.get("rule_url")
        findings.append({
            "rule_id": item.get("rule_id") or "",
            "severity": "warning" if item.get("severity") == "warning" else "error",
            "message": item.get("message") or item.get("title") or "",
            "rule_url": _rule_url(base_url, rule_url),
        })
    has_error = data.get("is_valid") is False or any(f["severity"] == "error" for f in findings)
    has_warning = any(f["severity"] == "warning" for f in findings)
    result["findings"] = findings
    result["status"] = "invalid" if has_error else ("warnings" if has_warning else "valid")
    if data.get("is_valid") is None and not has_error:
        result["status"] = "failed"
        result["note"] = ((data.get("verdict") or {}).get("text") or "The check gave no overall result.")
    elif has_error and not findings:
        result["note"] = (data.get("verdict") or {}).get("text") or ""
    if data.get("findings_omitted"):
        result["note"] = (result["note"] + f" {data['findings_omitted']} further findings not shown.").strip()
    result["quota"] = data.get("quota")
    result["livemode"] = data.get("livemode")
    return result


# Characters outside this set are percent-encoded, so the address cannot break the Markdown link or table cell.
URL_SAFE = ":/?#[]@!$&'*+,;=%~"


def _rule_url(base_url, rule_url):
    """Absolute, Markdown-safe address of the rule page; empty if missing or not http(s)."""
    if not rule_url or not isinstance(rule_url, str):
        return ""
    url = urllib.parse.urljoin(base_url + "/", rule_url.strip())
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        return ""
    return urllib.parse.quote(url, safe=URL_SAFE)


# --- Report -------------------------------------------------------------------------------------------------------

STATUS_LABEL = {"valid": "valid", "warnings": "warnings", "invalid": "invalid", "failed": "not checked"}


def failed(results, fail_on):
    bad = {"invalid", "failed"} | ({"warnings"} if fail_on == "warning" else set())
    return any(result["status"] in bad for result in results)


def _cell(text):
    text = " ".join(str(text).split())
    if len(text) > MAX_MESSAGE_LENGTH:
        text = text[:MAX_MESSAGE_LENGTH - 1] + "…"
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")


def summary_markdown(results, fail_on, fatal=""):
    lines = ["## E-invoice validation", ""]
    if fatal:
        lines += [f"**Stopped:** {_cell(fatal)}", ""]
    if results:
        lines += ["| File | Result | Errors | Warnings |", "|---|---|---|---|"]
        for result in results:
            errors = sum(1 for f in result["findings"] if f["severity"] == "error")
            warnings = sum(1 for f in result["findings"] if f["severity"] == "warning")
            lines.append(f"| `{_cell(result['file'])}` | {STATUS_LABEL[result['status']]} | {errors} | {warnings} |")
        lines.append("")
    for result in results:
        if not result["findings"] and not result["note"]:
            continue
        lines += [f"### `{_cell(result['file'])}`", ""]
        if result["note"]:
            lines += [_cell(result["note"]), ""]
        if result["findings"]:
            lines += ["| Rule | Severity | Message |", "|---|---|---|"]
            for finding in result["findings"]:
                rule = _cell(finding["rule_id"] or "–")
                if finding["rule_url"] and finding["rule_id"]:
                    rule = f"[{rule}]({finding['rule_url']})"
                lines.append(f"| {rule} | {finding['severity']} | {_cell(finding['message'])} |")
            lines.append("")
    # Plan quota only for live validations: test keys (livemode false) do not use it.
    quota = next((r["quota"] for r in reversed(results)
                  if isinstance(r.get("quota"), dict) and r.get("livemode") is not False), None)
    if quota and quota.get("remaining") is not None:
        lines += [f"Validations left this month: {quota['remaining']} of {quota.get('limit')}.", ""]
    lines.append(f"Fails on: `{fail_on}`.")
    return "\n".join(lines) + "\n"


def _annotation_value(text):
    return str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _annotation_property(text):
    return _annotation_value(text).replace(":", "%3A").replace(",", "%2C")


def print_annotations(results):
    for result in results:
        name = _annotation_property(result["file"])
        if result["status"] == "failed":
            print(f"::error file={name}::{_annotation_value('Not checked: ' + result['note'])}")
        for finding in result["findings"]:
            level = "warning" if finding["severity"] == "warning" else "error"
            title = finding["rule_id"] or "e-invoice"
            message = finding["message"] + (f" ({finding['rule_url']})" if finding["rule_url"] else "")
            print(f"::{level} file={name},title={_annotation_property(title)}::{_annotation_value(message)}")


def write_outputs(env, results):
    counts = {
        "files": len(results),
        "invalid": sum(1 for r in results if r["status"] in ("invalid", "failed")),
        "errors": sum(1 for r in results for f in r["findings"] if f["severity"] == "error"),
        "warnings": sum(1 for r in results for f in r["findings"] if f["severity"] == "warning"),
    }
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            for key, value in counts.items():
                handle.write(f"{key}={value}\n")
    return counts


def write_summary(env, text):
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(text)
    else:
        print(text)


def run(env=None, opener=urllib.request.urlopen, sleep=time.sleep):
    env = os.environ if env is None else env
    try:
        config = read_config(env)
        files = expand_files(config["patterns"], env.get("GITHUB_WORKSPACE") or ".")
        if not files:
            raise ConfigError("No file matches the input 'files': " + ", ".join(config["patterns"]))
        if len(files) > config["max_files"]:
            raise ConfigError(f"{len(files)} files match the input 'files', more than 'max-files' "
                              f"({config['max_files']}). Narrow the pattern or raise 'max-files'; every file "
                              "counts towards the validation quota.")
    except ConfigError as error:
        print(f"::error::{_annotation_value(error)}")
        write_summary(env, summary_markdown([], "error", fatal=str(error)))
        return 2

    root = env.get("GITHUB_WORKSPACE") or "."
    results, fatal = [], ""
    for path in files:
        print(f"Validating {path} ...", flush=True)
        try:
            result = check_file(os.path.join(root, path), config, opener, sleep)
        except FatalApiError as error:
            fatal = str(error)
            break
        result["file"] = path
        results.append(result)
    print_annotations(results)
    if fatal:
        print(f"::error::{_annotation_value(fatal)}")
    write_outputs(env, results)
    write_summary(env, summary_markdown(results, config["fail_on"], fatal))
    if fatal:
        return 2
    return 1 if failed(results, config["fail_on"]) else 0


if __name__ == "__main__":
    sys.exit(run())
