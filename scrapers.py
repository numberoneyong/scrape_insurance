#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Web scraping modules for insurance disclosure system
"""

import logging
import time
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
from bs4 import BeautifulSoup

from config import CONFIG
from models import ScrapingProgress
from utils import extract_attachment_url, get_maat_flag, get_department, is_pdf_file, get_metlife_disclosure_status, get_form_department


class WebScraper:
    """Base web scraper with common functionality"""

    def __init__(self, delay: float = None, timeout: Tuple[int, int] = None):
        self.delay = delay or CONFIG['DELAY']
        self.timeout = timeout or CONFIG['REQUEST_TIMEOUT']
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        })
        self.logger = logging.getLogger('insurance_scraper')

    def make_request(self, url: str, params: Dict = None, method: str = 'GET') -> Optional[requests.Response]:
        """Make HTTP request with error handling"""
        try:
            if method.upper() == 'GET':
                response = self.session.get(url, params=params, timeout=self.timeout)
            elif method.upper() == 'POST':
                response = self.session.post(url, data=params, timeout=self.timeout)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")

            response.raise_for_status()
            time.sleep(self.delay)  # Rate limiting
            return response

        except requests.RequestException as e:
            self.logger.error(f"Request failed for {url}: {e}")
            return None

    def download_file(self, file_url: str) -> Optional[bytes]:
        """Download file content"""
        response = self.make_request(file_url)
        if response:
            return response.content
        return None


class InsuranceDisclosureScraper(WebScraper):
    """Scraper for insurance disclosure system"""

    def __init__(self, base_url: str = None, page_unit: int = None, **kwargs):
        super().__init__(**kwargs)
        self.base_url = base_url or CONFIG['BASE_URL']
        self.page_unit = page_unit or CONFIG['PAGE_UNIT']

    def scrape_page(self, page_index: int, start_from_row: int = 0) -> Tuple[List[List[str]], List[str]]:
        """Scrape a single page of disclosure data"""
        self.logger.info(f"Scraping page {page_index + 1}")

        params = {
            'currentPageNo': page_index + 1,
            'pageUnit': self.page_unit,
            'pageIndex': page_index + 1
        }

        response = self.make_request(self.base_url, params)
        if not response:
            self.logger.error(f"Failed to fetch page {page_index + 1}")
            return [], []

        return self._parse_page_content(response.text, start_from_row)

    def _parse_page_content(self, html_content: str, start_from_row: int = 0) -> Tuple[List[List[str]], List[str]]:
        """Parse HTML content and extract disclosure data with headers"""
        soup = BeautifulSoup(html_content, 'html.parser')

        # Try multiple table selectors for different page types
        table_selectors = [
            'table.tbl_list',           # corpGov pages
            'table.table_t01',          # frequentDis pages
            'table[class*="table"]',    # Any table with "table" in class
            'table'                     # Fallback to any table
        ]

        table = None
        for selector in table_selectors:
            table = soup.select_one(selector)
            if table:
                self.logger.debug(f"Found table using selector: {selector}")
                break

        if not table:
            self.logger.warning("No table found on page")
            return [], []

        # Extract headers (similar to original scrape_insure.py)
        headers = []
        header_row = table.find('tr')
        if header_row and self._is_header_row(header_row):
            headers = [th.get_text(strip=True) for th in header_row.find_all(['th', 'td'])]
            self.logger.debug(f"Headers extracted: {headers}")

        # Get rows from tbody or directly from table
        tbody = table.find('tbody')
        if tbody:
            rows = tbody.find_all('tr')
        else:
            rows = table.find_all('tr')
            # Skip header row if no tbody
            if rows and self._is_header_row(rows[0]):
                rows = rows[1:]

        data = []
        for row_index, row in enumerate(rows):
            if row_index < start_from_row:
                continue

            try:
                row_data = self._extract_row_data(row)
                if row_data:
                    data.append(row_data)
                    self.logger.debug(f"Extracted row {row_index + 1}: {row_data[3][:50]}...")

            except Exception as e:
                self.logger.error(f"Error processing row {row_index + 1}: {e}")
                continue

        self.logger.info(f"Extracted {len(data)} rows from page")
        return data, headers

    def _is_header_row(self, row) -> bool:
        """Check if row is a header row"""
        # Check if row contains th elements or typical header text
        if row.find('th'):
            return True

        cells = row.find_all(['td', 'th'])
        if cells:
            first_cell_text = cells[0].get_text(strip=True).lower()
            header_keywords = ['회사명', 'company', '제목', 'title', '번호', 'no']
            return any(keyword in first_cell_text for keyword in header_keywords)

        return False

    def _extract_row_data(self, row) -> Optional[List[str]]:
        """Extract data from a table row"""
        cells = row.find_all('td')
        if len(cells) < 4:  # Minimum required cells
            return None

        try:
            # Handle different page structures
            if len(cells) >= 6:
                # corpGov format: 회사명, 보고서구분, 회계년도, 제목, 파일, 게시일자
                return self._extract_corpgov_row(cells)
            elif len(cells) == 5:
                # frequentDis format: 회사명, 제목, 첨부파일, 등록일, 조회수
                return self._extract_frequent_dis_row(cells)
            else:
                # Generic format: try to extract what we can
                return self._extract_generic_row(cells)

        except Exception as e:
            self.logger.error(f"Error extracting row data: {e}")
            return None

    def _extract_corpgov_row(self, cells) -> List[str]:
        """Extract data from corpGov page row"""
        company = cells[0].get_text(strip=True)
        report_type = cells[1].get_text(strip=True)
        fiscal_year = cells[2].get_text(strip=True)
        title = cells[3].get_text(strip=True)
        file_info = cells[4].get_text(strip=True)
        date = cells[5].get_text(strip=True)

        # Extract attachment URL from all cells (원본과 동일한 방식)
        row_html = ''.join(str(cell) for cell in cells)
        attachment_url = extract_attachment_url(row_html)

        # corpGov 컬럼 순서: 회사명, 보고서구분, 회계년도, 제목, 파일, 게시일자, 첨부파일URL, 한줄요약, 세줄요약
        # (매트 공시 유형, 담당부서 제외)
        return [
            company,
            report_type,
            fiscal_year,
            title,
            file_info,
            date,
            attachment_url,
            "",  # 한줄요약
            ""   # 세줄요약
        ]

    def _extract_frequent_dis_row(self, cells) -> List[str]:
        """Extract data from frequentDis page row"""
        company = cells[0].get_text(strip=True)
        form_number = cells[1].get_text(strip=True)  # 서식번호
        form_name = cells[2].get_text(strip=True)    # 서식명
        file_info = cells[3].get_text(strip=True)    # 파일
        date = cells[4].get_text(strip=True)         # 게시일자

        # Extract attachment URL from all cells (원본과 동일한 방식)
        row_html = ''.join(str(cell) for cell in cells)
        attachment_url = extract_attachment_url(row_html)

        # Get MetLife disclosure status and department based on form number
        metlife_disclosure = get_metlife_disclosure_status(form_number)
        form_department = get_form_department(form_number)

        # frequentDis 컬럼 순서: 회사명, 서식번호, 서식명, 파일, 게시일자, 첨부파일URL, 매트 공시 유형, 담당부서, 한줄요약, 세줄요약
        return [
            company,
            form_number,
            form_name,
            file_info,
            date,
            attachment_url,
            metlife_disclosure,  # 매트 공시 유형 (O/X)
            form_department,     # 담당부서
            "",  # 한줄요약
            ""   # 세줄요약
        ]

    def _extract_generic_row(self, cells) -> List[str]:
        """Extract data from generic row format"""
        # Fill with available data and empty strings for missing fields
        data = []

        # Try to map cells to our standard format
        for i in range(11):  # We need 11 fields total
            if i < len(cells):
                data.append(cells[i].get_text(strip=True))
            else:
                data.append("")

        # Try to extract attachment URL from any cell that might contain file links
        attachment_url = ""
        for cell in cells:
            url = extract_attachment_url(str(cell))
            if url:
                attachment_url = url
                break

        # Update attachment URL in the appropriate position
        if len(data) > 6:
            data[6] = attachment_url

        return data

    def get_total_pages(self) -> int:
        """Get total number of pages"""
        response = self.make_request(self.base_url, {'currentPageNo': 1, 'pageUnit': self.page_unit})
        if not response:
            return 0

        soup = BeautifulSoup(response.text, 'html.parser')

        # Try different pagination selectors
        pagination_selectors = [
            '.pagination .page-link',
            '.paging a',
            '.page_navi a',
            'div[class*="pag"] a'
        ]

        max_page = 1
        for selector in pagination_selectors:
            links = soup.select(selector)
            for link in links:
                text = link.get_text(strip=True)
                if text.isdigit():
                    max_page = max(max_page, int(text))

        # Alternative: look for total record count
        if max_page == 1:
            # Look for total count text
            total_text_patterns = [
                r'총\s*(\d+)건',
                r'전체\s*(\d+)건',
                r'Total\s*(\d+)',
                r'(\d+)\s*건'
            ]

            import re
            page_text = soup.get_text()
            for pattern in total_text_patterns:
                match = re.search(pattern, page_text)
                if match:
                    total_records = int(match.group(1))
                    max_page = (total_records + self.page_unit - 1) // self.page_unit
                    break

        self.logger.info(f"Detected {max_page} total pages")
        return max_page

    def scrape_all_pages(self, progress: ScrapingProgress = None) -> pd.DataFrame:
        """Scrape all pages and return DataFrame"""
        if progress is None:
            progress = ScrapingProgress()

        total_pages = self.get_total_pages()
        self.logger.info(f"Starting to scrape {total_pages} pages")

        all_data = progress.data or []
        start_page = progress.page - 1  # Convert to 0-based
        start_row = progress.row
        headers = []

        for page_index in range(start_page, total_pages):
            try:
                page_data, page_headers = self.scrape_page(page_index, start_row if page_index == start_page else 0)

                # Use headers from first page (like original scrape_insure.py)
                if not headers and page_headers:
                    headers = page_headers
                    self.logger.info(f"Headers extracted: {headers}")

                if page_data:
                    all_data.extend(page_data)
                    progress.data = all_data
                    progress.page = page_index + 1
                    progress.row = 0  # Reset row for next page
                    progress.completed_pages = page_index + 1

                start_row = 0  # Reset start_row after first page

            except Exception as e:
                self.logger.error(f"Error scraping page {page_index + 1}: {e}")
                continue

        self.logger.info(f"Scraping completed. Total records: {len(all_data)}")

        # Create column headers like original scrape_insure.py
        # The row extraction functions already include additional columns,
        # so we need to create complete column headers based on the data structure
        if 'frequentDis' in self.base_url:
            # frequentDis: 회사명, 서식번호, 서식명, 파일, 게시일자 + 추가 컬럼들
            columns = [
                '회사명', '서식번호', '서식명', '파일',
                '게시일자', '첨부파일URL', '매트 공시 유형', '담당부서', '한줄요약', '세줄요약'
            ]
        else:
            # corpGov: 매트 공시 유형, 담당부서 제외
            if headers:
                # Add additional columns to extracted headers
                additional_headers = ['첨부파일URL', '한줄요약', '세줄요약']
                columns = headers + additional_headers
            else:
                columns = [
                    '회사명', '보고서구분', '회계년도', '제목', '파일',
                    '게시일자', '첨부파일URL', '한줄요약', '세줄요약'
                ]

        # Create DataFrame
        df = pd.DataFrame(all_data, columns=columns)
        return df


class DocumentDownloader:
    """Document downloader with file type detection"""

    def __init__(self, session: requests.Session = None):
        self.session = session or requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        self.logger = logging.getLogger('insurance_scraper')

    def download_document(self, file_url: str) -> Tuple[Optional[bytes], str]:
        """Download document and return content with file type"""
        if not file_url:
            return None, "unknown"

        try:
            response = self.session.get(file_url, timeout=CONFIG['REQUEST_TIMEOUT'])
            response.raise_for_status()

            content = response.content
            file_type = self._detect_file_type(content, file_url, response.headers)

            return content, file_type

        except Exception as e:
            self.logger.error(f"Failed to download {file_url}: {e}")
            return None, "unknown"

    def _detect_file_type(self, content: bytes, url: str, headers: Dict) -> str:
        """Detect file type from content and headers"""
        if not content:
            return "unknown"

        # Check content type header
        content_type = headers.get('content-type', '').lower()
        if 'pdf' in content_type:
            return "pdf"
        elif 'officedocument' in content_type:
            return "docx"
        elif 'msword' in content_type:
            return "doc"

        # Check file extension from URL
        if is_pdf_file(url):
            return "pdf"

        # Check magic bytes
        if content.startswith(b'%PDF'):
            return "pdf"
        elif content.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
            return "ole"  # Could be DOC, XLS, or HWP
        elif content.startswith(b'PK'):
            return "zip"  # Could be DOCX, XLSX, etc.

        return "unknown"

    def is_downloadable(self, file_url: str) -> bool:
        """Check if file is downloadable"""
        if not file_url:
            return False

        try:
            response = self.session.head(file_url, timeout=5)
            return response.status_code == 200
        except:
            return False