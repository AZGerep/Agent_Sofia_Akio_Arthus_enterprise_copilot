import time
from typing import Dict
from src.utils.observability import capture_cost

class BudgetGovernor:
    """
    Elite FinOps & Governance Layer.
    Prevents runaway agent costs and enforces organizational quotas.
    """
    def __init__(self, daily_limit_usd: float = 50.0):
        self.daily_limit = daily_limit_usd
        self.usage_today: float = 0.0
        self.user_quotas: Dict[str, float] = {}
        self.last_reset = time.time()

    def _check_reset(self):
        """Daily reset logic."""
        if time.time() - self.last_reset > 86400:
            self.usage_today = 0.0
            self.user_quotas = {}
            self.last_reset = time.time()

    async def authorize_request(self, user_id: str, estimated_cost: float = 0.01):
        """
        Circuit Breaker: Blocks the agent BEFORE it makes an expensive call.
        """
        self._check_reset()
        
        # 1. Global Safety Check
        if self.usage_today >= self.daily_limit:
            raise PermissionError("GLOBAL_BUDGET_EXCEEDED: Sofia is in emergency lockdown.")

        # 2. Per-User Safety Check
        user_total = self.user_quotas.get(user_id, 0.0)
        if user_total > 5.0: # Hard limit per user per day
            raise PermissionError(f"USER_QUOTA_EXCEEDED: User {user_id} has reached their daily limit.")

        return True

    def record_usage(self, user_id: str, actual_cost: float):
        """Update quotas after execution."""
        self.usage_today += actual_cost
        self.user_quotas[user_id] = self.user_quotas.get(user_id, 0.0) + actual_cost

governor = BudgetGovernor()
