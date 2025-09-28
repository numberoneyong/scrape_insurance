#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI services for text summarization using OpenAI API
"""

import logging
import time
from typing import List, Tuple, Optional

from openai import OpenAI

from config import CONFIG, ERROR_MESSAGES
from models import OpenAIError, CircuitBreaker, SummaryResult
from utils import parse_combined_summary, get_text_hash


class OpenAIService:
    """OpenAI API service for text summarization"""

    def __init__(self, api_key: str, model: str = None):
        if not api_key:
            raise OpenAIError(ERROR_MESSAGES['OPENAI_API_KEY_MISSING'])

        self.client = OpenAI(api_key=api_key)
        self.model = model or CONFIG['SUMMARY_MODEL']
        self.circuit_breaker = CircuitBreaker(CONFIG['CIRCUIT_BREAKER_THRESHOLD'])
        self.logger = logging.getLogger('insurance_scraper')

    def summarize_text(self, text: str) -> SummaryResult:
        """Summarize single text using OpenAI API"""
        if self.circuit_breaker.is_open:
            return SummaryResult(error="OpenAI API circuit breaker is open")

        try:
            one_line, three_line = self._call_openai_with_retry(
                self._create_summary_prompt(),
                text,
                CONFIG['OPENAI_MAX_RETRIES']
            )
            self.circuit_breaker.call_succeeded()
            return SummaryResult(one_line=one_line, three_line=three_line)

        except Exception as e:
            self.circuit_breaker.call_failed()
            error_msg = f"{ERROR_MESSAGES['OPENAI_API_ERROR']}: {str(e)}"
            self.logger.error(error_msg)
            return SummaryResult(error=error_msg)

    def summarize_batch(self, texts: List[str]) -> List[SummaryResult]:
        """Summarize multiple texts in batch"""
        if self.circuit_breaker.is_open:
            return [SummaryResult(error="OpenAI API circuit breaker is open") for _ in texts]

        if not texts:
            return []

        try:
            results = self._summarize_batch_with_openai(texts)
            self.circuit_breaker.call_succeeded()
            return [SummaryResult(one_line=one, three_line=three) for one, three in results]

        except Exception as e:
            self.circuit_breaker.call_failed()
            error_msg = f"{ERROR_MESSAGES['OPENAI_API_ERROR']}: {str(e)}"
            self.logger.error(error_msg)
            return [SummaryResult(error=error_msg) for _ in texts]

    def _create_summary_prompt(self) -> str:
        """Create prompt for summarization"""
        return """다음 PDF 문서를 분석하여 두 가지 형태의 요약을 제공해주세요:

1. **한줄요약**: 문서의 핵심 내용을 '제목' 형태로 한 문장으로 요약
2. **세줄요약**: '주요 원인', '목적', '용도', '사유', '내용', '이유', '배경' 등을 중심으로 주요 내용과 수치(금액)를 3개 라인의 bullet point로 요약

응답 형식을 정확히 지켜주세요:
한줄요약: [한 문장 요약]
세줄요약:
• [첫 번째 주요 내용]
• [두 번째 주요 내용]
• [세 번째 주요 내용]"""

    def _create_batch_prompt(self, texts: List[str]) -> str:
        """Create prompt for batch summarization"""
        prompt = """다음은 여러 보험 관련 공시 문서들입니다. 각 문서마다 한줄요약과 세줄요약을 제공해주세요.

응답 형식:
<문서1>
한줄요약: [첫 번째 문서의 한줄요약]
세줄요약: [첫 번째 문서의 세줄요약]
</문서1>

<문서2>
한줄요약: [두 번째 문서의 한줄요약]
세줄요약: [두 번째 문서의 세줄요약]
</문서2>

문서들:

"""

        for i, text in enumerate(texts, 1):
            prompt += f"\n=== 문서 {i} ===\n{text[:2000]}\n"  # Limit each text to 2000 chars

        return prompt

    def _call_openai_with_retry(self, prompt: str, text: str, max_retries: int = 3) -> Tuple[str, str]:
        """Call OpenAI API with retry logic"""
        for attempt in range(max_retries):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": text[:4000]}  # Limit text length
                    ],
                    max_tokens=500,
                    temperature=0.3
                )

                content = response.choices[0].message.content.strip()
                return parse_combined_summary(content)

            except Exception as e:
                self.logger.warning(f"OpenAI API call failed (attempt {attempt + 1}): {e}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)  # Exponential backoff
                else:
                    raise

        return "", ""

    def _summarize_batch_with_openai(self, texts: List[str]) -> List[Tuple[str, str]]:
        """Summarize multiple texts in a single API call"""
        if not texts:
            return []

        # Limit batch size to avoid token limits
        max_batch_size = 5
        all_results = []

        for i in range(0, len(texts), max_batch_size):
            batch = texts[i:i + max_batch_size]
            batch_results = self._process_batch(batch)
            all_results.extend(batch_results)

        return all_results

    def _process_batch(self, batch: List[str]) -> List[Tuple[str, str]]:
        """Process a batch of texts"""
        try:
            prompt = self._create_batch_prompt(batch)

            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "user", "content": prompt}
                ],
                max_tokens=2000,
                temperature=0.3
            )

            content = response.choices[0].message.content
            return self._parse_batch_response(content, len(batch))

        except Exception as e:
            self.logger.error(f"Batch processing failed: {e}")
            # Fallback to individual processing
            return [self._call_openai_with_retry(self._create_summary_prompt(), text) for text in batch]

    def _parse_batch_response(self, content: str, expected_count: int) -> List[Tuple[str, str]]:
        """Parse batch response from OpenAI"""
        results = []

        # Split by document markers
        import re
        document_pattern = r'<문서(\d+)>(.*?)</문서\1>'
        matches = re.findall(document_pattern, content, re.DOTALL)

        for doc_num, doc_content in matches:
            # Extract one-line and three-line summaries
            one_line = ""
            three_line = ""

            lines = [line.strip() for line in doc_content.split('\n') if line.strip()]
            for line in lines:
                if line.startswith('한줄요약:'):
                    one_line = line.replace('한줄요약:', '').strip()
                elif line.startswith('세줄요약:'):
                    three_line = line.replace('세줄요약:', '').strip()

            results.append((one_line, three_line))

        # If parsing failed, try alternative parsing
        if len(results) != expected_count:
            self.logger.warning(f"Batch parsing mismatch: expected {expected_count}, got {len(results)}")
            # Fallback to simple splitting
            parts = content.split('문서')
            for i, part in enumerate(parts[1:expected_count+1]):  # Skip first empty part
                one_line, three_line = parse_combined_summary(part)
                if len(results) <= i:
                    results.append((one_line, three_line))
                else:
                    if not results[i][0]:  # If no one_line summary found
                        results[i] = (one_line, three_line)

        # Ensure we have the expected count
        while len(results) < expected_count:
            results.append(("", ""))

        return results[:expected_count]


class SummaryCache:
    """Simple in-memory cache for summaries"""

    def __init__(self, max_size: int = 1000):
        self.cache = {}
        self.max_size = max_size

    def get(self, text: str) -> Optional[SummaryResult]:
        """Get cached summary for text"""
        text_hash = get_text_hash(text)
        if text_hash in self.cache:
            one_line, three_line = self.cache[text_hash]
            return SummaryResult(one_line=one_line, three_line=three_line)
        return None

    def put(self, text: str, result: SummaryResult):
        """Cache summary result"""
        if not result.success:
            return  # Don't cache errors

        text_hash = get_text_hash(text)

        # Simple LRU: remove oldest if cache is full
        if len(self.cache) >= self.max_size:
            oldest_key = next(iter(self.cache))
            del self.cache[oldest_key]

        self.cache[text_hash] = (result.one_line, result.three_line)

    def clear(self):
        """Clear the cache"""
        self.cache.clear()


class SmartSummaryService:
    """Smart summary service with caching and batching"""

    def __init__(self, openai_service: OpenAIService, cache_size: int = 1000):
        self.openai_service = openai_service
        self.cache = SummaryCache(cache_size)
        self.pending_batch = []
        self.logger = logging.getLogger('insurance_scraper')

    def summarize(self, text: str) -> SummaryResult:
        """Summarize text with caching"""
        # Check cache first
        cached_result = self.cache.get(text)
        if cached_result:
            self.logger.debug("Using cached summary")
            return cached_result

        # Summarize and cache result
        result = self.openai_service.summarize_text(text)
        if result.success:
            self.cache.put(text, result)

        return result

    def add_to_batch(self, text: str):
        """Add text to batch for later processing"""
        self.pending_batch.append(text)

    def process_batch(self) -> List[SummaryResult]:
        """Process all pending texts in batch"""
        if not self.pending_batch:
            return []

        # Filter out cached texts
        uncached_texts = []
        results = []

        for text in self.pending_batch:
            cached_result = self.cache.get(text)
            if cached_result:
                results.append(cached_result)
            else:
                uncached_texts.append(text)
                results.append(None)  # Placeholder

        # Process uncached texts
        if uncached_texts:
            batch_results = self.openai_service.summarize_batch(uncached_texts)

            # Fill in the results and cache them
            uncached_index = 0
            for i, result in enumerate(results):
                if result is None:  # This was uncached
                    batch_result = batch_results[uncached_index]
                    results[i] = batch_result
                    if batch_result.success:
                        self.cache.put(uncached_texts[uncached_index], batch_result)
                    uncached_index += 1

        # Clear batch
        self.pending_batch.clear()
        return results

    def summarize_batch(self, texts: List[str]) -> List[SummaryResult]:
        """Summarize multiple texts individually (not batch processing)"""
        if not texts:
            return []

        results = []
        for text in texts:
            result = self.summarize(text)
            results.append(result)

        return results