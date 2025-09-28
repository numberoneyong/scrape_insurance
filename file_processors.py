#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
File processing modules for PDF, HWP, and Office documents
"""

import logging
import tempfile
import os
from io import BytesIO
from typing import Optional

from pypdf import PdfReader

from config import CONFIG, OCR_AVAILABLE, HWP_AVAILABLE, ERROR_MESSAGES
from models import FileProcessingResult
from utils import validate_file_size

if OCR_AVAILABLE:
    from pdf2image import convert_from_bytes
    import pytesseract
    from PIL import Image

if HWP_AVAILABLE:
    import olefile


class PDFProcessor:
    """PDF file processor with OCR fallback"""

    def __init__(self, max_pages: int = None, max_bytes: int = None):
        self.max_pages = max_pages or CONFIG['PDF_MAX_PAGES']
        self.max_bytes = max_bytes or CONFIG['PDF_MAX_BYTES']
        self.logger = logging.getLogger('insurance_scraper')

    def process(self, content: bytes) -> FileProcessingResult:
        """Process PDF content and extract text"""
        if not validate_file_size(content, self.max_bytes):
            return FileProcessingResult(
                error=f"File too large: {len(content)} bytes",
                file_type="pdf"
            )

        # Try regular PDF text extraction first
        text = self._extract_text_regular(content)
        self.logger.info(f"Regular PDF extraction result: {len(text)} characters")
        if len(text) >= 10:  # Sufficient text extracted
            self.logger.info(f"Regular PDF extraction successful: {len(text)} characters")
            return FileProcessingResult(text=text, file_type="pdf")

        # Fallback to OCR if regular extraction failed
        if OCR_AVAILABLE:
            self.logger.info(f"Regular PDF text extraction insufficient ({len(text)} chars), trying OCR")
            ocr_text = self._extract_text_with_ocr(content)
            if ocr_text:
                self.logger.info(f"PDF OCR fallback successful")
                return FileProcessingResult(text=ocr_text, file_type="pdf")

        return FileProcessingResult(
            error=ERROR_MESSAGES['PDF_EXTRACTION_FAILED'],
            file_type="pdf"
        )

    def _extract_text_regular(self, content: bytes) -> str:
        """Extract text using regular PDF reader"""
        try:
            pdf_reader = PdfReader(BytesIO(content))

            if len(pdf_reader.pages) == 0:
                return ""

            text_parts = []
            max_pages = min(len(pdf_reader.pages), self.max_pages)

            for i in range(max_pages):
                try:
                    page = pdf_reader.pages[i]
                    page_text = page.extract_text()
                    if page_text and page_text.strip():
                        text_parts.append(page_text)
                except Exception as page_error:
                    self.logger.debug(f"Failed to extract text from page {i+1}: {page_error}")
                    continue

            return "\n".join(text_parts).strip()

        except Exception as e:
            self.logger.debug(f"Regular PDF text extraction failed: {e}")
            return ""

    def _extract_text_with_ocr(self, content: bytes) -> str:
        """OCR을 사용하여 PDF에서 텍스트 추출 (원본과 동일)"""
        if not OCR_AVAILABLE:
            self.logger.debug("OCR libraries not available")
            return ""

        try:
            # PDF를 이미지로 변환 (첫 페이지들만) - 원본과 동일
            images = convert_from_bytes(content, first_page=1, last_page=min(self.max_pages, 3), dpi=200)
            ocr_text_parts = []

            for i, image in enumerate(images):
                try:
                    # 한국어 + 영어 OCR 실행 - 원본과 동일
                    text = pytesseract.image_to_string(image, lang='kor+eng')
                    if text and text.strip():
                        ocr_text_parts.append(text.strip())
                        self.logger.debug(f"OCR extracted text from page {i+1}: {len(text)} chars")
                except Exception as ocr_error:
                    self.logger.debug(f"OCR failed for page {i+1}: {ocr_error}")
                    continue

            ocr_text = "\n\n".join(ocr_text_parts).strip()
            if len(ocr_text) < 10:
                self.logger.debug(f"OCR text too short ({len(ocr_text)} chars)")
                return ""

            self.logger.info(f"OCR successfully extracted {len(ocr_text)} characters")
            return ocr_text

        except Exception as e:
            self.logger.debug(f"OCR processing failed: {e}")
            return ""


class HWPProcessor:
    """HWP file processor"""

    def __init__(self):
        self.logger = logging.getLogger('insurance_scraper')

    def process(self, content: bytes) -> FileProcessingResult:
        """Process HWP content"""
        if self._is_hwp_file(content):
            return FileProcessingResult(
                error=ERROR_MESSAGES['HWP_NOT_SUPPORTED'],
                file_type="hwp"
            )
        return FileProcessingResult(
            error="Not a valid HWP file",
            file_type="unknown"
        )

    def _is_hwp_file(self, file_content: bytes) -> bool:
        """Check if OLE file is HWP format"""
        if not HWP_AVAILABLE:
            self.logger.debug("olefile not available, cannot detect HWP files")
            return False

        try:
            # Save to temporary file for olefile analysis
            with tempfile.NamedTemporaryFile(delete=False) as temp_file:
                temp_file.write(file_content)
                temp_path = temp_file.name

            try:
                # Check for HWP characteristic streams
                with olefile.OleFileIO(temp_path) as ole:
                    streams = ole.listdir()

                    # HWP file characteristic streams
                    hwp_indicators = [
                        'HwpSummaryInformation',  # Ignoring special characters at the beginning
                        ['BodyText', 'Section0'],
                        'PrvText',
                        'FileHeader'
                    ]

                    # Convert stream names to strings for HWP feature checking
                    stream_names = [str(stream) for stream in streams]

                    # Judge as HWP if 2+ HWP streams found
                    found_indicators = 0
                    for indicator in hwp_indicators:
                        if isinstance(indicator, list):
                            # Check nested streams
                            if any(str(stream) == str(indicator) for stream in streams):
                                found_indicators += 1
                        else:
                            # Check single stream (including special characters)
                            if any(indicator in stream_name for stream_name in stream_names):
                                found_indicators += 1

                    # Judge as HWP file if 2+ HWP features found
                    return found_indicators >= 2

            finally:
                # Clean up temporary file
                try:
                    os.unlink(temp_path)
                except:
                    pass

        except Exception as e:
            self.logger.debug(f"HWP detection failed: {e}")
            return False


class OfficeProcessor:
    """Microsoft Office document processor"""

    def __init__(self):
        self.logger = logging.getLogger('insurance_scraper')

    def process(self, content: bytes, is_legacy: bool = False) -> FileProcessingResult:
        """Process Office document content"""
        try:
            # Try python-docx for DOCX files
            if not is_legacy and content.startswith(b'PK'):
                text = self._extract_docx_text(content)
                if text:
                    return FileProcessingResult(text=text, file_type="docx")

            # For legacy formats or if DOCX extraction fails
            error_msg = (ERROR_MESSAGES['LEGACY_OFFICE_FAILED'] if is_legacy
                        else ERROR_MESSAGES['OFFICE_EXTRACTION_FAILED'])

            return FileProcessingResult(error=error_msg, file_type="office")

        except Exception as e:
            self.logger.debug(f"Office document processing failed: {e}")
            return FileProcessingResult(
                error=ERROR_MESSAGES['OFFICE_EXTRACTION_FAILED'],
                file_type="office"
            )

    def _extract_docx_text(self, content: bytes) -> str:
        """Extract text from DOCX file"""
        try:
            import zipfile
            from xml.etree import ElementTree

            with zipfile.ZipFile(BytesIO(content), 'r') as docx:
                # Try to read document.xml
                if 'word/document.xml' in docx.namelist():
                    document_xml = docx.read('word/document.xml')
                    root = ElementTree.fromstring(document_xml)

                    # Extract text from XML
                    text_parts = []
                    for text_element in root.iter():
                        if text_element.text:
                            text_parts.append(text_element.text)

                    return '\n'.join(text_parts).strip()

        except Exception as e:
            self.logger.debug(f"DOCX text extraction failed: {e}")

        return ""


class FileProcessor:
    """Main file processor that handles all supported formats"""

    def __init__(self):
        self.pdf_processor = PDFProcessor()
        self.hwp_processor = HWPProcessor()
        self.office_processor = OfficeProcessor()
        self.logger = logging.getLogger('insurance_scraper')

    def process_file(self, content: bytes, file_url: str = "") -> FileProcessingResult:
        """Process file content based on file type"""
        if not content:
            return FileProcessingResult(error=ERROR_MESSAGES['FILE_EXTRACTION_FAILED'])

        # Check file size
        if len(content) > CONFIG['PDF_MAX_BYTES']:
            self.logger.debug(f"File too large: {len(content)} bytes")
            return FileProcessingResult(error=ERROR_MESSAGES['FILE_EXTRACTION_FAILED'])

        # Check if file is too small (likely empty)
        if len(content) < 1024:
            self.logger.debug(f"File too small, likely empty: {len(content)} bytes")
            return FileProcessingResult(error=ERROR_MESSAGES['FILE_EXTRACTION_FAILED'])

        # Determine file type based on header
        file_header = content[:10]

        if content.startswith(b'%PDF'):
            # PDF file
            return self.pdf_processor.process(content)

        elif content.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
            # OLE Compound Document (DOC, XLS, HWP etc.)
            self.logger.debug("OLE file detected, checking if HWP...")

            # Check if it's HWP file
            if self.hwp_processor._is_hwp_file(content):
                self.logger.info("HWP file detected, skipping text extraction")
                return self.hwp_processor.process(content)

            # Process as Microsoft Office legacy file
            self.logger.debug("Processing as Microsoft Office legacy file")
            return self.office_processor.process(content, is_legacy=True)

        elif content.startswith(b'PK'):
            # ZIP-based file (DOCX, XLSX etc.)
            return self.office_processor.process(content, is_legacy=False)

        else:
            self.logger.debug(f"Unknown file format: {file_header.hex()}")
            return FileProcessingResult(
                error=f"{ERROR_MESSAGES['UNSUPPORTED_FILE_FORMAT']} - 헤더: {file_header.hex()}",
                file_type="unknown"
            )