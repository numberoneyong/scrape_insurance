#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Configuration settings and constants for insurance scraper
"""

import os
from pathlib import Path
from typing import Dict, Any

# Library availability flags
try:
    from pdf2image import convert_from_bytes
    import pytesseract
    from PIL import Image
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

try:
    import olefile
    HWP_AVAILABLE = True
except ImportError:
    HWP_AVAILABLE = False

# Default configuration
DEFAULT_CONFIG = {
    'BASE_URL': 'https://pub.insure.or.kr/mngtDis/corpGov/list.do',
    'PAGE_UNIT': 30,
    'DELAY': 0.4,
    'PDF_MAX_PAGES': 5,
    'PDF_MAX_BYTES': 20971520,  # 20MB
    'SUMMARY_MODEL': 'gpt-4o-mini',
    'REQUEST_TIMEOUT': (5, 30),
    'OCR_TIMEOUT': 30,
    'OPENAI_MAX_RETRIES': 3,
    'CIRCUIT_BREAKER_THRESHOLD': 3,
}

# File type mappings
FILE_TYPE_EXTENSIONS = {
    'pdf': ['.pdf'],
    'hwp': ['.hwp'],
    'doc': ['.doc', '.docx'],
    'xls': ['.xls', '.xlsx'],
    'ppt': ['.ppt', '.pptx'],
}

# Error messages (matching original scrape_insure.py exactly)
ERROR_MESSAGES = {
    'HWP_NOT_SUPPORTED': 'HWP 파일 텍스트 추출 불가 - 한글과컴퓨터 전용 파일 형식으로 현재 지원하지 않음',
    'PDF_EXTRACTION_FAILED': 'PDF 텍스트 추출 실패',
    'LEGACY_OFFICE_FAILED': '레거시 Office 파일 텍스트 추출 실패 - DOC/XLS/PPT 등 구형 포맷은 지원하지 않음',
    'OFFICE_EXTRACTION_FAILED': 'Office 문서 텍스트 추출 실패 - 암호화되었거나 지원하지 않는 형식일 수 있음',
    'FILE_EXTRACTION_FAILED': '파일 텍스트 추출 실패 - 빈 파일이거나 처리 중 오류 발생',
    'UNSUPPORTED_FILE_FORMAT': '지원하지 않는 파일 형식',
    'OPENAI_API_KEY_MISSING': 'OPENAI_API_KEY not found. Please set the API key.',
    'OPENAI_API_ERROR': 'OpenAI API 호출 중 오류가 발생했습니다',
}

# Logging configuration
LOG_CONFIG = {
    'level': 'INFO',
    'format': '%(asctime)s - %(levelname)s - %(message)s',
    'filename': 'scrape_insure.log'
}

# MAAT (Mutual Aid Association Type) mappings
MAAT_MAPPING = {
    '70': '농수축협',
    '71': '새마을금고',
    '72': '신협',
    '73': '산림조합',
    '74': '수협',
}

# Department mappings
DEPARTMENT_MAPPING = {
    '210': '생명보험협회',
    '220': '손해보험협회',
}

# 매트라이프 생명의 MAAT 공시 유형 서식번호 리스트 (frequentDis 페이지용)
MAAT_FORM_NUMBERS = {
    "1",
    "6-2-4-1",
    "6-2-4-4",
    "6-2-5-1",
    "6-6-1-1",
    "6-7-1-1",
    "6-7-3-2",
    "6-7-3-4",
    "6-7-9-1",
    "6-7-9-2",
    "6-7-9-3",
    "6-7-9-9",
    "7-1-3",
    "7-2-1",
    "7-2-2"
}

# 서식번호별 담당부서 매핑 (frequentDis 페이지용)
FORM_DEPARTMENT_MAPPING = {
    "1": "Legal / 내부감사",
    "3": "준법경영팀",
    "5": "회계2팀",
    "6-1-1-1": "회계2팀",
    "6-1-1-4-가": "회계2팀",
    "6-1-1-5-가": "회계2팀",
    "6-1-2": "회계2팀",
    "6-1-6-1": "회계2팀",
    "6-1-7-1": "회계2팀",
    "6-2-4-1": "Legal",
    "6-2-4-2": "Legal",
    "6-2-4-3": "Legal",
    "6-2-4-4": "Legal",
    "6-2-5-1": "Legal",
    "6-5-2-1": "일반계정관리팀 / 제휴추진팀",
    "6-6-1-1": "회계2팀",
    "6-7-1-1": "회계2팀 / 재무운영",
    "6-7-3-2": "Legal",
    "6-7-3-4": "Legal",
    "6-7-7-2": "혁신경영",
    "6-7-7-3": "혁신경영",
    "6-7-9-1": "Legal",
    "6-7-9-2": "Legal",
    "6-7-9-3": "Legal",
    "6-7-9-9": "Legal",
    "7-1-1": "일반계정관리팀 / 제휴추진팀",
    "7-1-2": "일반계정관리팀 / 제휴추진팀",
    "7-1-3": "일반계정관리팀 / 제휴추진팀",
    "7-1-4": "일반계정관리팀 / 제휴추진팀",
    "7-2-1": "일반계정관리팀 / 제휴추진팀",
    "7-2-2": "일반계정관리팀 / 제휴추진팀"
}


def load_env_file():
    """Load environment variables from .env file"""
    env_path = Path('.env')
    if env_path.exists():
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    os.environ[key.strip()] = value.strip()


def get_config() -> Dict[str, Any]:
    """Get configuration with environment variable overrides"""
    config = DEFAULT_CONFIG.copy()

    # Override with environment variables if available
    env_mappings = {
        'INSURANCE_BASE_URL': 'BASE_URL',
        'INSURANCE_PAGE_UNIT': 'PAGE_UNIT',
        'INSURANCE_DELAY': 'DELAY',
        'INSURANCE_PDF_MAX_PAGES': 'PDF_MAX_PAGES',
        'INSURANCE_PDF_MAX_BYTES': 'PDF_MAX_BYTES',
        'INSURANCE_SUMMARY_MODEL': 'SUMMARY_MODEL',
    }

    for env_key, config_key in env_mappings.items():
        if env_key in os.environ:
            value = os.environ[env_key]
            # Convert to appropriate type
            if config_key in ['PAGE_UNIT', 'PDF_MAX_PAGES', 'PDF_MAX_BYTES']:
                config[config_key] = int(value)
            elif config_key in ['DELAY']:
                config[config_key] = float(value)
            else:
                config[config_key] = value

    return config


# Initialize configuration
load_env_file()
CONFIG = get_config()