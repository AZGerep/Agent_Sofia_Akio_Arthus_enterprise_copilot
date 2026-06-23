import os
import sys
import argparse
import requests

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.getenv("SOFIA_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--api-key", default=os.getenv("SOFIA_API_KEY", "dev-only-key-change-me"))
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    headers = {"X-API-Key": args.api_key}

    print(f"Executing End-to-End Golden Scenarios tests against {base_url}...")

    # Evaluate golden scenarios via the enterprise endpoint
    response = requests.get(f"{base_url}/api/sofia-enterprise/golden-scenarios/evaluate", headers=headers)
    if response.status_code != 200:
        print(f"Failed to evaluate golden scenarios. Status {response.status_code}: {response.text}")
        sys.exit(1)

    result = response.json()
    total = result.get("scenario_count", 0)
    passed = result.get("passed", 0)
    failed = result.get("failed", 0)

    print(f"Results: {passed}/{total} scenarios passed.")
    if failed > 0:
        print("\nFailed Scenarios:")
        for r in result.get("results", []):
            if not r.get("passed"):
                scenario = r.get("scenario", {})
                checks = r.get("checks", {})
                print(f" - {scenario.get('scenario_id')}: {scenario.get('title')}")
                for check_name, passed_check in checks.items():
                    if not passed_check:
                        print(f"   [Failed] {check_name}")
        sys.exit(1)

    print("\nAll End-to-End tests passed successfully! The agent is robust on the test dataset.")

if __name__ == "__main__":
    main()
