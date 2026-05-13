"""Evaluation pipeline for Sofia RAG outputs."""

import logging
from typing import Any, Dict

from datasets import Dataset
from ragas import evaluate
from ragas.metrics import answer_relevancy, faithfulness

logger = logging.getLogger(__name__)


class GerepEvaluator:
    """Quality assurance module for Sofia's cognitive outputs."""

    def __init__(self):
        self.metrics = [faithfulness, answer_relevancy]

    async def evaluate_interaction(self, query: str, context: str, answer: str) -> Dict[str, Any]:
        """Evaluate a single RAG interaction."""
        try:
            dataset = Dataset.from_dict({"question": [query], "contexts": [[context]], "answer": [answer]})
            results = evaluate(dataset, metrics=self.metrics)
            logger.info("Evaluation completed metrics=%s", list(getattr(results, "keys", lambda: [])()))
            return results
        except Exception as exc:
            logger.exception("Evaluation failed")
            return {"error": "evaluation_failed"}

    def log_diamond_metrics(self, results: Dict[str, Any]):
        """Log metrics in a format ingestible by Microsoft Fabric."""
        for metric, score in results.items():
            if isinstance(score, (int, float)):
                level = "SUCCESS" if score > 0.8 else "WARNING"
                logger.info("[EVAL][%s] metric=%s score=%.2f", level, metric, score)


evaluator = GerepEvaluator()
