#!/usr/bin/env python3
"""
Application Health Checker  (Problem Statement 2, objective 4)

Checks whether a web application is up and actually working, by making an HTTP
request and looking at the status code:

  * a status code in the expected list (200 by default)  -> UP
  * any other status code (404, 500, 503 ...)            -> DOWN
  * no answer at all (connection refused, DNS failure,
    timeout)                                             -> DOWN

It prints one row per URL with the status code and the response time, then a
summary. It can check several URLs in one run, retry a flaky endpoint, and log
to a file.

Run it like this:
  python3 scripts/app_health_checker.py --url http://localhost:4499/
  python3 scripts/app_health_checker.py --url http://localhost:4499/ --url https://example.com/
  python3 scripts/app_health_checker.py --url https://wisecow.local/ --insecure
  python3 scripts/app_health_checker.py --url http://localhost:4499/ --log-file /tmp/app-health.log

Exit codes (useful for cron or CI):
  0 = every URL is up
  1 = at least one URL is down
  2 = the script could not run (bad arguments)

Standard library only, no pip installs needed.
"""

import argparse
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime


def check_once(url, timeout, expected_codes, insecure):
    """Make one HTTP GET request.

    Returns (is_up, status_code, elapsed_ms, reason).
    status_code is None when no HTTP response arrived at all.
    """
    # A self-signed certificate is expected on a local cluster, so allow the
    # user to skip verification explicitly instead of failing mysteriously.
    context = ssl._create_unverified_context() if insecure else None
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "app-health-checker/1.0"})

    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            elapsed_ms = (time.time() - started) * 1000
            code = response.status
            if code in expected_codes:
                return True, code, elapsed_ms, ""
            return False, code, elapsed_ms, "unexpected status code %d" % code

    except urllib.error.HTTPError as error:
        # The server answered, but with an error status (4xx/5xx).
        elapsed_ms = (time.time() - started) * 1000
        code = error.code
        if code in expected_codes:
            return True, code, elapsed_ms, ""
        return False, code, elapsed_ms, "server returned %d %s" % (code, error.reason)

    except urllib.error.URLError as error:
        # No usable response: connection refused, DNS failure, TLS failure...
        elapsed_ms = (time.time() - started) * 1000
        return False, None, elapsed_ms, "connection failed: %s" % error.reason

    except socket.timeout:
        elapsed_ms = (time.time() - started) * 1000
        return False, None, elapsed_ms, "timed out after %ss" % timeout

    except Exception as error:  # anything unexpected still means "not healthy"
        elapsed_ms = (time.time() - started) * 1000
        return False, None, elapsed_ms, "error: %s" % error


def check_with_retries(url, args):
    """Try a URL up to args.attempts times before calling it DOWN."""
    reason = ""
    code = None
    elapsed_ms = 0.0
    for attempt in range(1, args.attempts + 1):
        is_up, code, elapsed_ms, reason = check_once(
            url, args.timeout, args.expected_codes, args.insecure
        )
        if is_up:
            return True, code, elapsed_ms, attempt, ""
        if attempt < args.attempts:
            time.sleep(args.interval)
    return False, code, elapsed_ms, args.attempts, reason


def format_report(results, now):
    """Build the table and summary lines."""
    url_width = max([len(url) for url, _, _, _, _, _ in results] + [len("URL")])
    url_width = min(max(url_width, 30), 60)

    lines = []
    lines.append("Application health check - %s" % now.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("-" * (url_width + 42))
    lines.append("%-*s %-7s %-5s %-8s %s" % (url_width, "URL", "Result", "Code", "Time", "Attempts"))
    lines.append("-" * (url_width + 42))

    for url, is_up, code, elapsed_ms, attempts, _ in results:
        shown_url = url if len(url) <= url_width else url[: url_width - 3] + "..."
        code_text = str(code) if code is not None else "-"
        lines.append("%-*s %-7s %-5s %-8s %d" % (
            url_width,
            shown_url,
            "UP" if is_up else "DOWN",
            code_text,
            "%.0fms" % elapsed_ms,
            attempts,
        ))
    lines.append("-" * (url_width + 42))

    up_count = sum(1 for result in results if result[1])
    down_count = len(results) - up_count
    lines.append("Summary: %d of %d URLs up, %d down." % (up_count, len(results), down_count))

    reasons = [(url, reason) for url, is_up, _, _, _, reason in results if not is_up and reason]
    if reasons:
        lines.append("")
        lines.append("Why the down URLs failed:")
        for url, reason in reasons:
            lines.append("  %s - %s" % (url, reason))

    return lines, up_count == len(results)


def parse_expected_codes(text):
    """Turn "200,204" into {200, 204}."""
    codes = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            codes.add(int(part))
        except ValueError:
            raise argparse.ArgumentTypeError(
                "--expected must be a comma separated list of status codes, got: %s" % text
            )
    if not codes:
        raise argparse.ArgumentTypeError("--expected needs at least one status code")
    return codes


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Check whether web applications are up, using their HTTP status codes.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--url", action="append", required=True,
                        help="URL to check. Repeat the flag to check several URLs.")
    parser.add_argument("--timeout", type=float, default=5.0,
                        help="seconds to wait for a response")
    parser.add_argument("--attempts", type=int, default=2,
                        help="how many times to try each URL before calling it DOWN")
    parser.add_argument("--interval", type=float, default=2.0,
                        help="seconds to wait between attempts")
    parser.add_argument("--expected", default="200", type=parse_expected_codes,
                        dest="expected_codes",
                        help="status codes that count as healthy, comma separated")
    parser.add_argument("--insecure", action="store_true",
                        help="skip TLS certificate verification (needed for a self-signed certificate)")
    parser.add_argument("--log-file", default=None,
                        help="also append the report to this file")
    args = parser.parse_args(argv)

    if args.attempts < 1:
        parser.error("--attempts must be 1 or more")
    if args.timeout <= 0:
        parser.error("--timeout must be greater than 0")
    return args


def main(argv=None):
    args = parse_args(argv)

    results = []
    for url in args.url:
        is_up, code, elapsed_ms, attempts, reason = check_with_retries(url, args)
        results.append((url, is_up, code, elapsed_ms, attempts, reason))

    lines, all_up = format_report(results, datetime.now())
    print("\n".join(lines))

    if args.log_file:
        with open(args.log_file, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
            handle.write("\n\n")
        print("\nReport appended to %s" % args.log_file)

    return 0 if all_up else 1


if __name__ == "__main__":
    sys.exit(main())
