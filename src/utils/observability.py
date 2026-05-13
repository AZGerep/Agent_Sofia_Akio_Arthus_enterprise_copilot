import os
import time
from typing import Any, Callable
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
from functools import wraps

# Setup OTEL with Azure Monitor
if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    trace.set_tracer_provider(TracerProvider())
    tracer = trace.get_tracer(__name__)
    exporter = AzureMonitorTraceExporter.from_connection_string(
        os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING")
    )
    trace.get_tracer_provider().add_span_processor(BatchSpanProcessor(exporter))
else:
    tracer = trace.get_tracer(__name__)

def trace_node(name: str):
    """
    Elite Decorator to trace LangGraph nodes.
    Captures latency, success, and tokens (if available).
    """
    def decorator(func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            with tracer.start_as_current_span(f"node.{name}") as span:
                start_time = time.perf_counter()
                try:
                    result = await func(*args, **kwargs)
                    span.set_attribute("status", "success")
                    return result
                except Exception as e:
                    span.record_exception(e)
                    span.set_attribute("status", "error")
                    raise
                finally:
                    duration = time.perf_counter() - start_time
                    span.set_attribute("node.duration_ms", duration * 1000)
        return wrapper
    return decorator

def capture_cost(tokens_used: int, model: str):
    """SRE: Custom metric for FinOps visibility."""
    current_span = trace.get_current_span()
    if current_span:
        current_span.set_attribute("genai.usage.tokens", tokens_used)
        current_span.set_attribute("genai.model", model)
        # Cost Logic (Estimation)
        cost = (tokens_used / 1000) * 0.002 # Simplified
        current_span.set_attribute("genai.cost_usd", cost)
