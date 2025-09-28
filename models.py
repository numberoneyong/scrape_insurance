#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Data models and exceptions for insurance scraper
"""

from typing import Dict, List, Optional, Tuple


class OpenAIError(Exception):
    """OpenAI API 관련 예외"""
    pass


class CircuitBreaker:
    """간단한 Circuit Breaker 패턴 구현"""

    def __init__(self, failure_threshold: int = 3):
        self.failure_threshold = failure_threshold
        self.failure_count = 0
        self.is_open = False

    def call_failed(self):
        self.failure_count += 1
        if self.failure_count >= self.failure_threshold:
            self.is_open = True

    def call_succeeded(self):
        self.failure_count = 0
        self.is_open = False


class ScrapingProgress:
    """스크래핑 진행상황 관리"""

    def __init__(self):
        self.page = 1
        self.row = 0
        self.data: List[List[str]] = []
        self.headers: List[str] = []
        self.completed_pages: int = 0
        self.total_rows: int = 0

    def to_dict(self) -> Dict:
        return {
            'page': self.page,
            'row': self.row,
            'data': self.data,
            'headers': self.headers,
            'completed_pages': self.completed_pages,
            'total_rows': self.total_rows
        }

    @classmethod
    def from_dict(cls, data: Dict) -> 'ScrapingProgress':
        progress = cls()
        progress.page = data.get('page', 1)
        progress.row = data.get('row', 0)
        progress.data = data.get('data', [])
        progress.headers = data.get('headers', [])
        progress.completed_pages = data.get('completed_pages', 0)
        progress.total_rows = data.get('total_rows', 0)
        return progress


class FileProcessingResult:
    """파일 처리 결과"""

    def __init__(self, text: str = "", error: Optional[str] = None, file_type: str = "unknown"):
        self.text = text
        self.error = error
        self.file_type = file_type
        self.success = error is None

    def __str__(self) -> str:
        if self.success:
            return self.text
        return self.error or "Unknown error"


class SummaryResult:
    """요약 결과"""

    def __init__(self, one_line: str = "", three_line: str = "", error: Optional[str] = None):
        self.one_line = one_line
        self.three_line = three_line
        self.error = error
        self.success = error is None

    def to_tuple(self) -> Tuple[str, str]:
        return (self.one_line, self.three_line)