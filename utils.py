#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Utility functions for insurance scraper
"""

import hashlib
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Tuple

from config import CONFIG, LOG_CONFIG, MAAT_MAPPING, DEPARTMENT_MAPPING, MAAT_FORM_NUMBERS, FORM_DEPARTMENT_MAPPING


def setup_logging() -> logging.Logger:
    """Setup logging configuration"""
    logger = logging.getLogger('insurance_scraper')
    logger.setLevel(getattr(logging, LOG_CONFIG['level']))

    if not logger.handlers:
        # File handler
        file_handler = logging.FileHandler(LOG_CONFIG['filename'], encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)

        # Console handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)

        # Formatter
        formatter = logging.Formatter(LOG_CONFIG['format'])
        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)

        logger.addHandler(file_handler)
        logger.addHandler(console_handler)

    return logger


def get_text_hash(text: str) -> str:
    """Generate SHA-256 hash of text for caching"""
    return hashlib.sha256(text.encode()).hexdigest()


def extract_attachment_url(row_html: str) -> str:
    """Extract attachment URL from row HTML"""
    import re

    # Pattern 1: fn_fileDown for both corpGov and frequentDis pages (원본과 동일)
    match = re.search(r"fn_fileDown\(['\"]([^'\"]+)['\"],['\"]([^'\"]+)['\"]\)", row_html)
    if match:
        file_no, seq = match.groups()
        return f"https://pub.insure.or.kr/FileDown.do?fileNo={file_no}&seq={seq}"

    # Pattern 2: fnFileDown (alternative pattern)
    match = re.search(r"fnFileDown\('([^']+)',\s*'([^']+)'\)", row_html)
    if match:
        file_no, seq = match.groups()
        return f"https://pub.insure.or.kr/FileDown.do?fileNo={file_no}&seq={seq}"

    # Pattern 3: fn_goView for frequentDis pages (backup pattern)
    match = re.search(r"fn_goView\('([^']+)',\s*'([^']+)'\)", row_html)
    if match:
        company_code, doc_id = match.groups()
        # Convert to document view URL format
        return f"https://pub.insure.or.kr/mngtDis/frequentDis/view.do?companyCode={company_code}&docId={doc_id}"

    # Pattern 4: Direct href links
    match = re.search(r'href="([^"]*FileDown\.do[^"]*)"', row_html)
    if match:
        return f"https://pub.insure.or.kr{match.group(1)}"

    return ""


def get_maat_flag(form_number: str) -> str:
    """Get MAAT flag from form number"""
    if len(form_number) >= 2:
        return MAAT_MAPPING.get(form_number[:2], "")
    return ""


def get_department(form_number: str) -> str:
    """Get department from form number"""
    if len(form_number) >= 3:
        return DEPARTMENT_MAPPING.get(form_number[:3], "")
    return ""


def get_metlife_disclosure_status(form_number: str) -> str:
    """Get MetLife disclosure status (O/X) based on form number for frequentDis pages"""
    if not form_number:
        return ""
    return "O" if form_number in MAAT_FORM_NUMBERS else "X"


def get_form_department(form_number: str) -> str:
    """Get department based on exact form number match for frequentDis pages"""
    if not form_number:
        return ""
    return FORM_DEPARTMENT_MAPPING.get(form_number, "")


def is_pdf_file(file_url: str) -> bool:
    """Check if URL points to a PDF file"""
    if not file_url:
        return False

    # URL에서 파라미터 제거
    url_without_params = file_url.split('?')[0]

    # 파일 확장자 체크
    if url_without_params.lower().endswith('.pdf'):
        return True

    # 파일다운로드 URL인 경우 실제 요청을 통해 확인
    if 'FileDown.do' in file_url:
        try:
            import requests
            response = requests.head(file_url, timeout=5)
            content_type = response.headers.get('content-type', '').lower()
            if 'application/pdf' in content_type:
                return True

            # Content-Disposition 헤더에서 파일명 확인
            content_disposition = response.headers.get('content-disposition', '')
            if 'filename' in content_disposition and '.pdf' in content_disposition.lower():
                return True
        except:
            pass

    return False


def parse_combined_summary(content: str) -> Tuple[str, str]:
    """Parse combined summary response from OpenAI (same as original scrape_insure.py)"""
    try:
        # 기본값
        one_line_summary = ""
        three_line_summary = ""

        # 한줄요약 추출
        if "한줄요약:" in content:
            lines = content.split('\n')
            for line in lines:
                if line.strip().startswith("한줄요약:"):
                    one_line_summary = line.replace("한줄요약:", "").strip()
                    break

        # 세줄요약 추출
        if "세줄요약:" in content:
            # 세줄요약 섹션 찾기
            summary_section = content.split("세줄요약:")[1] if "세줄요약:" in content else ""
            bullet_points = []

            for line in summary_section.split('\n'):
                line = line.strip()
                if line.startswith('•') or line.startswith('-') or line.startswith('*'):
                    bullet_points.append(line)

            if bullet_points:
                three_line_summary = '\n'.join(bullet_points)

        # fallback: 파싱 실패 시 전체 텍스트에서 추출
        if not one_line_summary and not three_line_summary:
            lines = content.split('\n')
            if len(lines) >= 4:
                one_line_summary = lines[0].strip()
                three_line_summary = '\n'.join([line.strip() for line in lines[1:4] if line.strip()])

        return one_line_summary, three_line_summary

    except Exception as e:
        # 파싱 실패 시 전체 내용을 한줄요약으로 사용
        return content[:100] + "..." if len(content) > 100 else content, ""


def load_progress(resume_file: Optional[str]) -> Dict:
    """Load progress from file"""
    if not resume_file or not Path(resume_file).exists():
        return {}

    try:
        with open(resume_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError) as e:
        logger = logging.getLogger('insurance_scraper')
        logger.warning(f"Failed to load progress file {resume_file}: {e}")
        return {}


def save_progress(progress_file: str, page: int, row: int, data: list, headers: list):
    """Save progress to file"""
    progress_data = {
        'page': page,
        'row': row,
        'data': data,
        'headers': headers,
        'timestamp': datetime.now().isoformat()
    }

    try:
        with open(progress_file, 'w', encoding='utf-8') as f:
            json.dump(progress_data, f, ensure_ascii=False, indent=2)
    except IOError as e:
        logger = logging.getLogger('insurance_scraper')
        logger.error(f"Failed to save progress: {e}")


def cleanup_progress(progress_file: str):
    """Clean up progress file"""
    try:
        if Path(progress_file).exists():
            os.remove(progress_file)
    except OSError:
        pass  # Ignore errors during cleanup


def normalize_whitespace(text: str) -> str:
    """Normalize whitespace in text"""
    if not text:
        return ""
    # Replace multiple whitespaces with single space
    return re.sub(r'\s+', ' ', text.strip())


def truncate_text(text: str, max_length: int = 1000) -> str:
    """Truncate text to maximum length"""
    if len(text) <= max_length:
        return text
    return text[:max_length] + "..."


def validate_file_size(file_content: bytes, max_size: int) -> bool:
    """Validate file size"""
    return len(file_content) <= max_size


def get_file_extension(filename: str) -> str:
    """Get file extension from filename"""
    return Path(filename).suffix.lower()


def is_valid_url(url: str) -> bool:
    """Check if URL is valid"""
    if not url:
        return False
    return url.startswith(('http://', 'https://'))


def clean_filename(filename: str) -> str:
    """Clean filename for safe file operations"""
    # Remove invalid characters
    invalid_chars = '<>:"/\\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, '_')
    return filename[:255]  # Limit filename length