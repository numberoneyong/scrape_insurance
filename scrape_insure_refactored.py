#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
보험공시시스템 지배구조 공시 스크래핑 모듈 (리팩터링 버전)
https://pub.insure.or.kr/mngtDis/corpGov/list.do

OCR 기능을 위해서는 다음 시스템 요구사항이 필요합니다:
- poppler-utils (PDF to image conversion)
- tesseract-ocr (OCR engine)
- tesseract-ocr-kor (Korean language data)

macOS: brew install poppler tesseract tesseract-lang
Ubuntu/Debian: sudo apt-get install poppler-utils tesseract-ocr tesseract-ocr-kor
"""

import argparse
import os
from pathlib import Path
from typing import List, Optional

import pandas as pd

from config import CONFIG
from models import OpenAIError, ScrapingProgress
from utils import setup_logging, load_progress, save_progress, cleanup_progress
from file_processors import FileProcessor
from ai_services import OpenAIService, SmartSummaryService
from scrapers import InsuranceDisclosureScraper, DocumentDownloader


class InsuranceScraper:
    """Main insurance scraper class"""

    def __init__(self, args):
        self.args = args
        self.logger = setup_logging()

        # Initialize services
        self._initialize_services()

        # Progress tracking
        self.progress_file = f"{args.out}_progress.json"
        self.progress = self._load_progress()

        self.logger.info("Insurance scraper initialized")

    def _initialize_services(self):
        """Initialize all required services"""
        # File processor
        self.file_processor = FileProcessor()

        # Web scraper
        self.scraper = InsuranceDisclosureScraper(
            base_url=self.args.url,
            page_unit=self.args.page_unit,
            delay=self.args.delay
        )

        # Document downloader
        self.downloader = DocumentDownloader(self.scraper.session)

        # AI services (if not disabled)
        if not self.args.no_summary:
            api_key = os.environ.get('OPENAI_API_KEY')
            if not api_key:
                raise OpenAIError("OPENAI_API_KEY not found. Please set the API key.")

            openai_service = OpenAIService(api_key, self.args.summary_model)
            self.summary_service = SmartSummaryService(openai_service)
        else:
            self.summary_service = None

    def _load_progress(self) -> ScrapingProgress:
        """Load scraping progress"""
        if self.args.resume_file:
            progress_data = load_progress(self.args.resume_file)
            if progress_data:
                self.logger.info(f"Resuming from page {progress_data.get('page', 1)}")
                return ScrapingProgress.from_dict(progress_data)

        return ScrapingProgress()

    def _save_progress(self, page: int, row: int, data: List[List], headers: List[str]):
        """Save scraping progress"""
        save_progress(self.progress_file, page, row, data, headers)

    def _cleanup_progress(self):
        """Clean up progress file"""
        cleanup_progress(self.progress_file)

    def _process_document(self, file_url: str) -> str:
        """Process a single document and extract text"""
        if not file_url:
            return ""

        try:
            # Download document
            content, file_type = self.downloader.download_document(file_url)
            if not content:
                return ""

            # Process document
            result = self.file_processor.process_file(content, file_url)
            return str(result)

        except Exception as e:
            self.logger.error(f"Document processing failed for {file_url}: {e}")
            return ""

    def _process_summaries_for_page(self, data: List[List[str]], page_num: int, total_pages: int) -> List[List[str]]:
        """Process summaries for documents in a single page - row by row processing"""
        if not self.summary_service or self.args.no_summary:
            return data

        processed_data = []

        # Determine column indices based on URL type
        is_frequent_dis = 'frequentDis' in self.args.url

        if is_frequent_dis:
            # frequentDis (회계년도 제외): 첨부파일URL(5), 매트 공시 유형(6), 담당부서(7), 한줄요약(8), 세줄요약(9)
            url_col_idx = 5
            one_line_idx = 8
            three_line_idx = 9
        else:
            # corpGov: 첨부파일URL(6), 한줄요약(7), 세줄요약(8)
            url_col_idx = 6
            one_line_idx = 7
            three_line_idx = 8

        for i, row in enumerate(data):
            # Make a copy of the row to modify
            current_row = row.copy()

            # Ensure row has enough columns
            while len(current_row) <= three_line_idx:
                current_row.append("")

            if len(row) <= url_col_idx:  # Skip invalid rows
                processed_data.append(current_row)
                continue

            file_url = row[url_col_idx] if url_col_idx < len(row) else ""
            has_summary = (len(row) > one_line_idx and row[one_line_idx] and
                          str(row[one_line_idx]).strip() and
                          str(row[one_line_idx]).strip() != "" and
                          str(row[one_line_idx]).strip() != "nan")

            # Process each row individually
            if file_url and not has_summary:  # Has URL but no summary yet
                doc_num = i + 1 + (page_num - 1) * len(data)  # Global document number
                self.logger.info(f"Page {page_num}/{total_pages}, Document {i+1}/{len(data)}: {row[3][:50] if len(row) > 3 else 'Unknown'}...")

                # Extract text from document
                text = self._process_document(file_url)

                if text and len(text) > 50:  # Only summarize if sufficient text
                    self.logger.info(f"Generating summary for document {doc_num}...")

                    # Call OpenAI API for this single document
                    result = self.summary_service.summarize(text)

                    if result.success:
                        current_row[one_line_idx] = result.one_line  # One-line summary
                        current_row[three_line_idx] = result.three_line  # Three-line summary
                        self.logger.info(f"Summary generated for document {doc_num}")
                    else:
                        current_row[one_line_idx] = result.error or "요약 생성 실패"
                        current_row[three_line_idx] = ""
                        self.logger.warning(f"Summary generation failed for document {doc_num}: {result.error}")
                else:
                    self.logger.debug(f"No text extracted for document {doc_num}, skipping summary")

            processed_data.append(current_row)

        return processed_data

    def _save_intermediate_results(self, data: List[List[str]], headers: List[str], page_num: int, total_pages: int):
        """Save intermediate results to final output file after each page"""
        try:
            import pandas as pd
            from pathlib import Path

            # Create DataFrame with current accumulated data
            df = pd.DataFrame(data, columns=headers)

            # Save to the final output file (overwrite with updated data)
            output_path = Path(self.args.out)
            df.to_excel(output_path, index=False, engine='openpyxl')
            self.logger.info(f"Page {page_num}/{total_pages} completed. Results updated in: {output_path} ({len(df)} total records)")

        except Exception as e:
            self.logger.warning(f"Failed to save intermediate results for page {page_num}: {e}")

    def scrape_all_pages(self) -> pd.DataFrame:
        """Scrape all pages with per-page Excel saving"""
        self.logger.info("Starting to scrape all pages")

        try:
            # Determine total pages
            total_pages = self.scraper.get_total_pages()
            if hasattr(self.args, 'max_pages') and self.args.max_pages:
                total_pages = min(self.args.max_pages, total_pages)

            self.logger.info(f"Processing {total_pages} pages with per-page saving")

            # Initialize accumulating data
            all_data = []
            headers = []

            # Process each page individually
            for page_index in range(total_pages):
                try:
                    self.logger.info(f"Processing page {page_index + 1}/{total_pages}")

                    # Scrape single page
                    page_data, page_headers = self.scraper.scrape_page(page_index)

                    # Use headers from first page
                    if not headers and page_headers:
                        headers = page_headers
                        # Add summary columns based on URL type
                        if 'frequentDis' in self.args.url:
                            # frequentDis: 회사명, 서식번호, 서식명, 파일, 게시일자 + 추가 컬럼들
                            headers = ['회사명', '서식번호', '서식명', '파일', '게시일자', '첨부파일URL', '매트 공시 유형', '담당부서', '한줄요약', '세줄요약']
                        else:
                            # corpGov: 매트 공시 유형, 담당부서 제외
                            headers = ['회사명', '보고서구분', '회계년도', '제목', '파일', '게시일자', '첨부파일URL', '한줄요약', '세줄요약']

                    if page_data:
                        # Process summaries for this page
                        if not self.args.no_summary:
                            processed_page_data = self._process_summaries_for_page(page_data, page_index + 1, total_pages)
                        else:
                            processed_page_data = page_data

                        # Add processed page data to accumulated data
                        all_data.extend(processed_page_data)

                        # Save intermediate results after each page
                        self._save_intermediate_results(all_data, headers, page_index + 1, total_pages)

                except Exception as e:
                    self.logger.error(f"Error processing page {page_index + 1}: {e}")
                    continue

            # Create final DataFrame
            df = pd.DataFrame(all_data, columns=headers)

            # Apply filters
            df = self._apply_filters(df)

            self.logger.info(f"Scraping completed. Final dataset: {len(df)} records")
            return df

        except Exception as e:
            self.logger.error(f"Scraping failed: {e}")
            raise

    def _apply_filters(self, df: pd.DataFrame) -> pd.DataFrame:
        """Apply command line filters to DataFrame"""
        original_count = len(df)

        # MAAT filter
        if self.args.disable_maat:
            df = df[df['MAAT'] == '']
            self.logger.info(f"MAAT filter applied: {original_count} -> {len(df)} records")

        # Department filter
        if self.args.disable_department:
            df = df[df['협회구분'] == '']
            self.logger.info(f"Department filter applied: {len(df)} records remain")

        return df

    def save_to_excel(self, df: pd.DataFrame):
        """Save DataFrame to Excel file"""
        try:
            output_path = Path(self.args.out)
            df.to_excel(output_path, index=False, engine='openpyxl')
            self.logger.info(f"Final data saved to {output_path}")

        except Exception as e:
            self.logger.error(f"Failed to save Excel file: {e}")
            raise

    def run(self):
        """Run the complete scraping process"""
        try:
            self.logger.info("Starting insurance disclosure scraping")

            # Scrape all pages
            df = self.scrape_all_pages()

            # Save results
            self.save_to_excel(df)

            # Clean up
            self._cleanup_progress()

            self.logger.info("Scraping completed successfully")
            return df

        except Exception as e:
            self.logger.error(f"Scraping process failed: {e}")
            raise

        finally:
            # Always try to save progress on exit
            if hasattr(self, 'progress') and self.progress.data:
                self._save_progress(
                    self.progress.page,
                    self.progress.row,
                    self.progress.data,
                    ['회사명', '보고서구분', '회계년도', '제목', '파일',
                     '게시일자', '첨부파일URL', '한줄요약', '세줄요약', 'MAAT', '협회구분']
                )


def parse_arguments():
    """Parse command line arguments"""
    parser = argparse.ArgumentParser(description="보험공시시스템 지배구조 공시 스크래핑")

    parser.add_argument('--url', default=CONFIG['BASE_URL'],
                       help='Base URL for scraping')
    parser.add_argument('--page-unit', type=int, default=CONFIG['PAGE_UNIT'],
                       help='Number of records per page')
    parser.add_argument('--delay', type=float, default=CONFIG['DELAY'],
                       help='Delay between requests (seconds)')
    parser.add_argument('--out', default='insurance_disclosure.xlsx',
                       help='Output Excel file path')
    parser.add_argument('--pdf-max-pages', type=int, default=CONFIG['PDF_MAX_PAGES'],
                       help='Maximum PDF pages to process')
    parser.add_argument('--pdf-max-bytes', type=int, default=CONFIG['PDF_MAX_BYTES'],
                       help='Maximum PDF file size in bytes')
    parser.add_argument('--summary-model', default=CONFIG['SUMMARY_MODEL'],
                       help='OpenAI model for summarization')
    parser.add_argument('--no-summary', action='store_true',
                       help='Skip document summarization')
    parser.add_argument('--resume-file', type=str,
                       help='Resume from previous progress file')
    parser.add_argument('--disable-maat', action='store_true',
                       help='Exclude MAAT (상호금융) records')
    parser.add_argument('--disable-department', action='store_true',
                       help='Exclude department (협회구분) records')
    parser.add_argument('--max-pages', type=int, default=None,
                       help='Maximum number of pages to scrape')

    return parser.parse_args()


def main():
    """Main entry point"""
    try:
        args = parse_arguments()

        # Create scraper and run
        scraper = InsuranceScraper(args)
        scraper.run()

        print(f"✅ Scraping completed successfully! Results saved to: {args.out}")

    except KeyboardInterrupt:
        print("\n❌ Scraping interrupted by user")
        return 1

    except Exception as e:
        print(f"❌ Scraping failed: {e}")
        return 1

    return 0


if __name__ == "__main__":
    exit(main())