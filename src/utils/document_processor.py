"""
Document Processor for GEREP Insurance.
Uses Docling for high-accuracy extraction from PDFs, Office docs, and images.
Phase 14: Enhanced with multimodal support (audio + document formats).
"""

import os
import logging
from pathlib import Path
from typing import Optional, List, Dict, Any

logger = logging.getLogger(__name__)

# Phase 14: Multimodal format constants
AUDIO_FORMATS = ["mp3", "wav", "m4a", "webm", "flac"]
DOCUMENT_FORMATS = ["pdf", "docx", "xlsx", "pptx", "png", "jpg", "jpeg"]

try:
    from docling.datamodel.base_models import InputDocument
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_parser import DocumentParser
    from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline
    DOCLING_AVAILABLE = True
except ImportError:
    DOCLING_AVAILABLE = False


class GerepDocumentProcessor:
    """
    Document processor for insurance documents.
    Supports: PDF, DOCX, XLSX, PPTX, images (PNG, JPG, JPEG)
    
    Uses Docling for high-accuracy extraction (97.9% table accuracy).
    
    Phase 14: Added validate_format() and extract_text_from_audio() for multimodal.
    """
    
    def __init__(self):
        self.logger = logging.getLogger(self.__class__.__name__)
        self._pipeline_options = None
        self._parser = None
    
    def validate_format(self, filename: str, allowed_formats: Optional[List[str]] = None) -> bool:
        """
        Validate file format by extension.
        
        Args:
            filename: File name or path
            allowed_formats: List of allowed extensions (default: DOCUMENT_FORMATS)
            
        Returns:
            True if format is allowed
        """
        formats = allowed_formats or DOCUMENT_FORMATS
        ext = filename.lower().split(".")[-1] if "." in filename else ""
        return ext in formats
    
    async def extract_text_from_audio(self, audio_path: str) -> str:
        """
        Extract text from audio using Whisper API.
        
        Phase 14: Placeholder for audio transcription.
        In production, integrate with Azure OpenAI Whisper deployment.
        
        Args:
            audio_path: Path to audio file
            
        Returns:
            Transcribed text
        """
        ext = Path(audio_path).suffix.lower().lstrip(".")
        
        if ext not in AUDIO_FORMATS:
            raise ValueError(f"Unsupported audio format: {ext}. Allowed: {AUDIO_FORMATS}")
        
        self.logger.info("Audio transcription requested filename=%s", Path(audio_path).name)
        raise NotImplementedError("audio_transcription_not_configured")
        
    @property
    def pipeline_options(self):
        if self._pipeline_options is None:
            self._pipeline_options = PdfPipelineOptions(
                do_ocr=True,
                do_table=True,
                ocr_lang=["fr", "en"],
            )
        return self._pipeline_options
    
    @property
    def parser(self):
        if self._parser is None:
            self._parser = DocumentParser(
                pipeline_options=self.pipeline_options
            )
        return self._parser
    
    def _get_input_doc(self, file_path: str) -> InputDocument:
        """Create InputDocument from file path."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        return InputDocument.from_file(path=str(path))
    
    async def process_file(self, file_path: str) -> Dict[str, Any]:
        """
        Process a document and return structured output.
        
        Args:
            file_path: Path to document (PDF, DOCX, XLSX, PPTX, PNG, JPG)
            
        Returns:
            Dict with keys: markdown, json, file_info
        """
        if not DOCLING_AVAILABLE:
            raise ImportError("docling not installed. Run: pip install docling")
        
        self.logger.info("Processing document filename=%s", Path(file_path).name)
        
        try:
            input_doc = self._get_input_doc(file_path)
            result = self.parser.parse(input_doc)
            
            return {
                "markdown": result.markdown,
                "json": result.export_to_dict(),
                "file_info": {
                    "filename": os.path.basename(file_path),
                    "size": os.path.getsize(file_path),
                    "format": Path(file_path).suffix.lower()
                },
                "success": True
            }
        except Exception as e:
            self.logger.exception("Document processing failed")
            return {
                "markdown": "",
                "json": None,
                "error": "document_processing_failed",
                "success": False
            }
    
    async def extract_text(self, file_path: str) -> str:
        """Extract text from document as Markdown."""
        result = await self.process_file(file_path)
        return result.get("markdown", "")
    
    async def extract_structured(self, file_path: str) -> Dict[str, Any]:
        """Extract structured JSON with document elements."""
        result = await self.process_file(file_path)
        return result.get("json", {})
    
    async def process_batch(self, file_paths: List[str]) -> List[Dict[str, Any]]:
        """Process multiple documents."""
        results = []
        for fp in file_paths:
            result = await self.process_file(fp)
            results.append(result)
        return results


def get_document_processor() -> GerepDocumentProcessor:
    """Lazy initialization singleton."""
    if not hasattr(get_document_processor, '_instance'):
        get_document_processor._instance = GerepDocumentProcessor()
    return get_document_processor._instance


async def process_document(file_path: str) -> Dict[str, Any]:
    """
    Process a document using Docling.
    
    Supports:
    - PDF files (.pdf)
    - Word documents (.docx)
    - Excel spreadsheets (.xlsx)
    - PowerPoint (.pptx)
    - Images (.png, .jpg, .jpeg)
    """
    processor = get_document_processor()
    return await processor.process_file(file_path)


async def extract_to_markdown(file_path: str) -> str:
    """Extract document content as Markdown."""
    result = await process_document(file_path)
    return result.get("markdown", "")


if __name__ == "__main__":
    import asyncio
    asyncio.run(extract_to_markdown("sample.pdf"))