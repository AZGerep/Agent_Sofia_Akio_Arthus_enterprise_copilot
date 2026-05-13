"""HTTP smoke test for deployed Agent Sofia API."""
from __future__ import annotations

import argparse
import os
import sys
import uuid

import requests


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.getenv("SOFIA_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--api-key", default=os.getenv("SOFIA_API_KEY"))
    parser.add_argument("--skip-chat", action="store_true")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    headers = {"X-API-Key": args.api_key} if args.api_key else {}

    readiness = requests.get(f"{base_url}/health/readiness", timeout=10)
    if readiness.status_code >= 500:
        print(f"readiness failed: {readiness.status_code} {readiness.text}")
        return 1

    if not args.skip_chat:
        payload = {
            "user_id": "smoke-test-user",
            "thread_id": str(uuid.uuid4()),
            "query": "Bonjour, peux-tu expliquer comment fonctionne un remboursement santé ?",
        }
        response = requests.post(f"{base_url}/chat", json=payload, headers=headers, timeout=30)
        if response.status_code not in {200, 202}:
            print(f"chat failed: {response.status_code} {response.text}")
            return 1
        body = response.json()
        if not body.get("reply"):
            print(f"chat returned no reply: {body}")
            return 1

    print("smoke test ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
