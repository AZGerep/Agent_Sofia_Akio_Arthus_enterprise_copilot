"""Logging and observability configuration for Sofia."""

import logging
import os
import sys

try:
    from opencensus.ext.azure.log_exporter import AzureLogHandler
except Exception:  # pragma: no cover - optional dependency absent in local tests
    AzureLogHandler = None  # type: ignore[assignment]


def setup_logging(name: str = "gerep_sofia") -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter(
        '{"timestamp": "%(asctime)s", "name": "%(name)s", "level": "%(levelname)s", "message": "%(message)s"}'
    )

    if not any(isinstance(handler, logging.StreamHandler) for handler in logger.handlers):
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    instrumentation_key = os.getenv("APPINSIGHTS_INSTRUMENTATIONKEY")
    if instrumentation_key and AzureLogHandler is not None and not any(isinstance(handler, AzureLogHandler) for handler in logger.handlers):
        try:
            az_handler = AzureLogHandler(connection_string=f"InstrumentationKey={instrumentation_key}")
            az_handler.setFormatter(formatter)
            logger.addHandler(az_handler)
            logger.info("Azure Application Insights logging enabled")
        except Exception:
            logger.exception("Failed to initialize Azure Application Insights logging")

    return logger


logger = setup_logging()
