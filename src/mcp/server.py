import os
import io
import json
import logging
from typing import Any
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

# We import the Fabric Client we just created
from src.mcp.fabric_client import FabricClient
from src.utils.document_processor import get_document_processor

# Configure logging
logging.basicConfig(level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")))
logger = logging.getLogger(__name__)


def _tool_error(code: str) -> str:
    return json.dumps({"success": False, "error": code}, ensure_ascii=False)

# Initialize the MCP Server
mcp = FastMCP("GerepFabricMCP")
fabric_client = FabricClient()

# Schema for Pydantic
class WorkspaceRequest(BaseModel):
    pass

class SemanticModelRequest(BaseModel):
    workspace_id: str = Field(description="The unique GUID of the Fabric workspace")

class DaxQueryRequest(BaseModel):
    dataset_id: str = Field(description="The GUID of the semantic model (dataset)")
    query: str = Field(description="The DAX query to execute against the model")

@mcp.tool()
async def get_workspaces() -> str:
    """Retrieves all Microsoft Fabric Workspaces accessible by the system."""
    try:
        workspaces = await fabric_client.list_workspaces()
        return json.dumps(workspaces, indent=2)
    except Exception as e:
        logger.exception("MCP tool get_workspaces failed")
        return _tool_error("fabric_workspaces_unavailable")

@mcp.tool()
async def get_semantic_models(workspace_id: str) -> str:
    """Retrieves all semantic models (Power BI datasets) within a given workspace."""
    try:
        models = await fabric_client.list_semantic_models(workspace_id)
        return json.dumps(models, indent=2)
    except Exception as e:
        logger.exception("MCP tool get_semantic_models failed")
        return _tool_error("semantic_models_unavailable")

@mcp.tool()
async def run_dax_query(dataset_id: str, query: str) -> str:
    """Executes a DAX query against a Fabric semantic model to calculate KPIs."""
    try:
        results = await fabric_client.execute_dax_query(dataset_id, query)
        return json.dumps(results, indent=2)
    except Exception as e:
        logger.exception("MCP tool run_dax_query failed")
        return _tool_error("dax_query_failed")

@mcp.tool()
async def trigger_fabric_notebook(workspace_id: str, notebook_id: str, parameters: str = "{}") -> str:
    """Triggers a Spark Notebook job within Microsoft Fabric. Parameters must be a JSON string."""
    try:
        parsed_params = json.loads(parameters)
        results = await fabric_client.execute_notebook(workspace_id, notebook_id, parsed_params)
        return json.dumps(results, indent=2)
    except json.JSONDecodeError:
        return "Error: parameters must be a valid JSON string."
    except Exception as e:
        logger.exception("MCP tool trigger_fabric_notebook failed")
        return _tool_error("notebook_trigger_failed")

@mcp.tool()
async def run_lakehouse_sql(workspace_id: str, lakehouse_id: str, sql_query: str) -> str:
    """Executes a native SQL query against a Fabric Data Warehouse/Lakehouse SQL endpoint."""
    try:
        results = await fabric_client.query_lakehouse_sql(workspace_id, lakehouse_id, sql_query)
        return results
    except Exception as e:
        logger.exception("MCP tool run_lakehouse_sql failed")
        return _tool_error("lakehouse_sql_failed")

@mcp.tool()
async def process_insurance_document(file_path: str) -> str:
    """
    Process insurance documents using Docling (97.9% table accuracy).
    
    Supported formats: PDF, DOCX, XLSX, PPTX, PNG, JPG, JPEG
    
    Args:
        file_path: Path to the document file (can be a local path or URL)
        
    Returns:
        Extracted text in Markdown format ready for RAG
    """
    try:
        processor = get_document_processor()
        result = await processor.process_file(file_path)
        
        if result.get("success"):
            markdown = result.get("markdown", "")
            return f"## Document Processed: {result['file_info']['filename']}\n\n{markdown}"
        else:
            return _tool_error("document_processing_failed")
    except Exception as e:
        logger.exception("MCP tool process_insurance_document failed")
        return _tool_error("document_processing_failed")

@mcp.tool()
async def extract_document_json(file_path: str) -> str:
    """
    Extract document as structured JSON with element-level details.
    
    Returns JSON with: type, bbox, confidence for each element (heading, table, paragraph, etc.)
    Useful for structured data extraction from forms.
    
    Args:
        file_path: Path to the document file
        
    Returns:
        Structured JSON output
    """
    try:
        processor = get_document_processor()
        result = await processor.process_file(file_path)
        
        if result.get("success"):
            json_data = result.get("json", {})
            return json.dumps(json_data, indent=2, ensure_ascii=False)
        else:
            return _tool_error("document_json_extraction_failed")
    except Exception as e:
        logger.exception("MCP tool extract_document_json failed")
        return _tool_error("document_json_extraction_failed")

@mcp.tool()
async def ingest_document_to_rag(file_path: str, chunk_size: int = 1000) -> str:
    """
    Complete pipeline: Process document and add to RAG vector store.
    
    Extracts text, chunks it, and indexes into the knowledge base.
    
    Args:
        file_path: Path to document
        chunk_size: Size of text chunks (default 1000)
        
    Returns:
        Summary of ingestion
    """
    try:
        from src.utils.rag_ingestion import ingest_and_index
        result = await ingest_and_index(file_path, chunk_size)
        return json.dumps(result, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.exception("MCP tool ingest_document_to_rag failed")
        return _tool_error("rag_ingestion_failed")

# In Azure Container Apps we expose the raw ASGI app via SSE
# FastMCP provides `mcp.run()` but for custom ASGI hosting with Uvicorn:
# fastmcp provides `mcp.get_asgi_app()` in recent versions.
app = mcp.get_asgi_app()
