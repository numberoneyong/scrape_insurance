# Insurance Disclosure Scraper (Refactored)

리팩터링된 보험공시시스템 스크래퍼 모듈입니다.

## 파일 구조

- `scrape_insure_refactored.py` - 메인 스크래퍼 실행 파일
- `models.py` - 데이터 모델 및 예외 클래스
- `config.py` - 설정 관리 및 상수
- `utils.py` - 유틸리티 함수들
- `file_processors.py` - 파일 처리 (PDF, HWP, Office)
- `ai_services.py` - OpenAI API 서비스
- `scrapers.py` - 웹 스크래핑 모듈

## 명령어 옵션

### 기본 사용법
```bash
python scrape_insure_refactored.py [OPTIONS]
```

### 사용 가능한 옵션들

#### URL 설정
```bash
--url URL                    # 스크래핑할 기본 URL (기본값: corpGov URL)
```

#### 페이지 설정
```bash
--page-unit NUMBER           # 페이지당 레코드 수 (기본값: 30)
--max-pages NUMBER           # 최대 스크래핑 페이지 수
```

#### 출력 설정
```bash
--out FILENAME               # 출력 Excel 파일 경로 (기본값: insurance_disclosure.xlsx)
```

#### PDF 처리 설정
```bash
--pdf-max-pages NUMBER       # PDF 최대 처리 페이지 수 (기본값: 5)
--pdf-max-bytes NUMBER       # PDF 최대 파일 크기 (바이트, 기본값: 20971520)
```

#### AI 요약 설정
```bash
--summary-model MODEL        # OpenAI 모델명 (기본값: gpt-4o-mini)
--no-summary                 # 문서 요약 건너뛰기 (빠른 테스트용)
```

#### 네트워크 설정
```bash
--delay SECONDS             # 요청 간 지연 시간 (기본값: 0.4초)
```

#### 진행 상황 관리
```bash
--resume-file FILENAME      # 이전 진행 상황 파일에서 재시작
```

#### 필터링 옵션
```bash
--disable-maat              # MAAT (상호금융) 레코드 제외
--disable-department        # 협회구분 레코드 제외
```

## 사용 예시

### 1. 기본 실행 (corpGov URL, 모든 페이지)
```bash
python scrape_insure_refactored.py --out result.xlsx
```

### 2. frequentDis URL 스크래핑
```bash
python scrape_insure_refactored.py \
  --url https://pub.insure.or.kr/mngtDis/frequentDis/list.do \
  --out frequentdis.xlsx
```

### 3. 제한된 페이지 수로 테스트
```bash
python scrape_insure_refactored.py \
  --max-pages 3 \
  --no-summary \
  --out test.xlsx
```

### 4. 상세 설정으로 실행
```bash
python scrape_insure_refactored.py \
  --url https://pub.insure.or.kr/mngtDis/corpGov/list.do \
  --page-unit 50 \
  --max-pages 10 \
  --pdf-max-pages 10 \
  --summary-model gpt-4o \
  --delay 0.5 \
  --out detailed_result.xlsx
```

### 5. 진행 상황에서 재시작
```bash
python scrape_insure_refactored.py \
  --resume-file insurance_disclosure_progress.json \
  --out resumed_result.xlsx
```

### 6. 필터링 적용
```bash
python scrape_insure_refactored.py \
  --disable-maat \
  --disable-department \
  --out filtered_result.xlsx
```

### 7. 빠른 헤더 확인 (요약 없이 1페이지만)
```bash
python scrape_insure_refactored.py \
  --max-pages 1 \
  --no-summary \
  --out header_check.xlsx
```

## 환경 변수 설정

OpenAI API 사용을 위해 환경 변수를 설정해야 합니다:

```bash
export OPENAI_API_KEY="your-api-key-here"
```

## 지원 기능

- ✅ PDF 텍스트 추출 (pypdf + OCR 폴백)
- ✅ HWP 파일 감지 및 처리
- ✅ OpenAI API를 통한 문서 요약 (한줄요약/세줄요약)
- ✅ MetLife 공시 유형 판정 (frequentDis용, O/X)
- ✅ 서식번호별 담당부서 매핑
- ✅ 페이지별 중간 저장 (최종 파일에 누적 업데이트)
- ✅ 에러 복구 및 진행 상황 추적
- ✅ 회로 차단기 패턴으로 API 오류 처리
- ✅ 첨부파일 URL 자동 추출

## 출력 컬럼 구조

### corpGov URL 결과
- 회사명, 보고서구분, 회계년도, 제목, 파일, 게시일자
- 첨부파일URL, 한줄요약, 세줄요약

### frequentDis URL 결과
- 회사명, 서식번호, 서식명, 파일, 게시일자
- 첨부파일URL, 매트 공시 유형, 담당부서, 한줄요약, 세줄요약
