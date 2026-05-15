
import hashlib
import sys
from unittest.mock import MagicMock

# Mock pydantic
mock_pydantic = MagicMock()
sys.modules["pydantic"] = mock_pydantic

from src.agents.ab_testing import ABTestingFramework

def test_ab_testing_sha256_hash_deterministic():
    """Verify that user allocation uses SHA-256 and is deterministic."""
    print("Running test_ab_testing_sha256_hash_deterministic...")
    # Use a secret key to ensure hash values are stable for the test
    secret_key = "test_secret"
    framework = ABTestingFramework(secret_key=secret_key)

    test_id = "test_abc"
    mock_test = MagicMock()
    mock_test.allocation = 0.5
    framework._tests[test_id] = mock_test

    user_id = "user123"

    # 1. Check determinism
    variant1 = framework.get_variant(test_id, user_id)
    variant2 = framework.get_variant(test_id, user_id)
    assert variant1 == variant2
    print("  - Determinism check passed")

    # 2. Check SHA-256 usage
    hash_input = f"{user_id}:{test_id}:{secret_key}"
    expected_hash = int(hashlib.sha256(hash_input.encode()).hexdigest(), 16)
    expected_variant = "a" if (expected_hash % 100) / 100 < 0.5 else "b"

    assert variant1 == expected_variant
    print(f"  - SHA-256 check passed (Variant: {variant1})")

if __name__ == "__main__":
    try:
        test_ab_testing_sha256_hash_deterministic()
        print("ALL TESTS PASSED")
    except Exception as e:
        print(f"TEST FAILED: {e}")
        sys.exit(1)
