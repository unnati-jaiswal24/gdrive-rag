"""Run live assignment questions against a configured, local RAG API.

Output is JSON Lines on stdout. Keep it local: it may contain private data.
This records evidence and latency, not automated correctness scores.
"""
import argparse
import json
import time

import requests

QUESTIONS = (
    "What is our refund policy?",
    "What are our company policies on compliance?",
    "How many earned leaves does an intern get?",
    "What is the hotel limit for grade G7 in a Tier 2 city?",
    "What should I do if I lose my laptop?",
    "What does SOP-SEC-014 cover?",
    "What is the annual learning budget?",
    "What are the payment terms with Kaveri Logistics?",
    "When are supplier deliveries?",
    "What is the CEO's salary?",
    "What is our stock option policy?",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    failed = False
    for query in QUESTIONS:
        started = time.monotonic()
        record = {"query": query}
        try:
            response = requests.post(
                args.base_url.rstrip("/") + "/ask", json={"query": query}, timeout=args.timeout
            )
            record["http_status"] = response.status_code
            response.raise_for_status()
            record["response"] = response.json()
        except (requests.RequestException, ValueError) as exc:
            record["error"] = type(exc).__name__
            failed = True
        record["latency_seconds"] = round(time.monotonic() - started, 3)
        print(json.dumps(record, ensure_ascii=False), flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
