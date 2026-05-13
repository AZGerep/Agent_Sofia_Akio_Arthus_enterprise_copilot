"""RAG ingestion pipeline for Gerep Hub."""

import logging
import os
from pathlib import Path

from langchain_community.document_loaders import UnstructuredPDFLoader

from .vector_store import get_memory

logger = logging.getLogger(__name__)


async def ingest_contracts(directory_path: str) -> None:
    """Ingest all PDFs from the specified directory into the knowledge base."""
    data_path = Path(directory_path).resolve()
    if not data_path.exists() or not data_path.is_dir():
        logger.error("Ingestion directory does not exist path_hash=%s", hash(str(data_path)))
        return

    pdf_files = list(data_path.glob("*.pdf"))
    logger.info("Found insurance contracts to ingest count=%s", len(pdf_files))

    all_docs = []
    for pdf in pdf_files:
        try:
            logger.info("Parsing contract filename=%s with layout-aware loader", pdf.name)
            loader = UnstructuredPDFLoader(str(pdf), mode="elements", strategy="fast")
            docs = loader.load()
            for doc in docs:
                doc.metadata["source"] = pdf.name
            all_docs.extend(docs)
            logger.info("Parsed elements filename=%s count=%s", pdf.name, len(docs))
        except Exception:
            logger.exception("Failed to parse contract filename=%s", pdf.name)

    if all_docs:
        await get_memory().add_documents(all_docs)
        logger.info("Knowledge base updated total_elements=%s", len(all_docs))
    else:
        logger.warning("No documents were successfully ingested")


if __name__ == "__main__":
    import asyncio

    logging.basicConfig(level=logging.INFO)
    data_dir = os.path.join(os.getcwd(), "data", "contracts")
    asyncio.run(ingest_contracts(data_dir))
