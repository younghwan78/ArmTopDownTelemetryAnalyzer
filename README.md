# 📊 Perfetto CamSW Analyzer

Android Camera HAL 프로세스의 스레드별 성능을 분석하고, ARM Top-Down Microarchitecture (Level 1) 기반의 진단 리포트를 자동 생성하는 파이프라인입니다.

Perfetto 트레이스에서 수집된 PMU(Performance Monitoring Unit) 카운터를 추출하여 메트릭을 계산하고, LLM API를 활용한 아키텍처 레벨 분석 인사이트가 포함된 HTML 리포트를 생성합니다.

---

## 주요 기능

| 기능 | 설명 |
|------|------|
| **PMU 데이터 추출** | Perfetto Trace Processor API로 `.pftrace`에서 스레드별 하드웨어 카운터 추출 |
| **Top-Down Level 1 분석** | IPC, Frontend Bound, Backend Bound, Bad Speculation 메트릭 자동 계산 |
| **프로세스 타겟팅** | `config.yaml`로 분석 대상 프로세스 필터링 + 상위 N개 스레드 랭킹 |
| **외부 SQL 쿼리** | `sql/` 디렉터리의 `.sql` 파일로 쿼리 관리 (코드 수정 없이 변경 가능) |
| **LLM 인사이트** | OpenAI-compatible API 연동 (stub 모드 지원) |
| **HTML 리포트** | 다크 모드, 조건부 하이라이트, 소팅 가능한 프리미엄 리포트 |
| **Mock 모드** | 실제 트레이스 없이 Mock 데이터로 전체 파이프라인 검증 |

---

## Quick Start

### 설치

```bash
pip install -r requirements.txt
```

### Mock 데이터로 실행

```bash
python main.py --mock --scenario "Mock_CameraHAL_4K"
```

생성된 `output/report.html`을 브라우저에서 확인합니다.

### 실제 트레이스 분석

```bash
python main.py --trace capture.pftrace --scenario "4K_Recording"
```

---

## CLI 사용법

```
usage: main.py [-h] [--trace TRACE] [--config CONFIG] [--scenario SCENARIO]
               [--output OUTPUT] [--top-n TOP_N] [--mock] [--verbose]
```

| 인자 | 설명 | 기본값 |
|------|------|--------|
| `--trace` | `.pftrace` 파일 경로 | — |
| `--config` | `config.yaml` 경로 | `./config.yaml` |
| `--scenario` | 시나리오 이름 | 파일명에서 추출 |
| `--output` | 출력 HTML 경로 | `output/report.html` |
| `--top-n` | 분석할 상위 스레드 수 | `config.yaml` 값 (20) |
| `--mock` | Mock 데이터로 실행 | `false` |
| `--verbose` | 상세 로깅 | `false` |

### 예시

```bash
# 상위 10개 스레드만 분석
python main.py --mock --top-n 10

# 특정 config 사용
python main.py --trace cap.pftrace --config /path/to/config.yaml

# 커스텀 출력 경로
python main.py --mock --output reports/my_report.html
```

---

## 설정 (`config.yaml`)

설정은 다음 우선순위로 적용됩니다:

```
CLI 인자 > 환경변수 > config.yaml > 기본값
```

```yaml
trace_processor:
  binary_path: null          # null이면 자동 다운로드, 회사 환경에서는 수동 경로 지정
  timeout_seconds: 60

analysis:
  process_filter:            # 타겟 프로세스 이름 패턴 (SQL LIKE)
    - "%camera%"
    - "%hal%"
  min_cpu_cycles: 10000000   # 노이즈 제거 임계값
  top_n_threads: 20          # 분석할 상위 스레드 수
  ranking_metric: "CPU_CYCLES"

llm:
  api_url: null              # 회사 엔드포인트 URL
  api_key: null              # 환경변수 LLM_API_KEY 로도 설정 가능
  model: "gpt-4"
  stub_mode: true            # true면 실제 API 호출하지 않음

sql:
  query_dir: "sql"           # SQL 스크립트 디렉터리
```

### 환경변수

| 환경변수 | 설명 |
|----------|------|
| `PERFETTO_TP_BIN` | Trace Processor 바이너리 경로 |
| `LLM_API_KEY` | LLM API 인증 키 |
| `LLM_API_URL` | LLM API 엔드포인트 URL |

---

## 프로젝트 구조

```
28_Perfetto_CamSW_Analyzer/
├── main.py                  # CLI 진입점
├── config.yaml              # 환경 설정
├── trace_parser.py          # Perfetto 데이터 추출 + config 로드
├── metric_calculator.py     # ARM Top-Down Level 1 메트릭 연산
├── llm_analyzer.py          # LLM 인사이트 생성 (OpenAI-compatible)
├── report_generator.py      # Jinja2 HTML 리포트 렌더링
├── sql/
│   ├── process_summary.sql  # 프로세스 레벨 PMU 쿼리
│   └── pmu_by_thread.sql    # 스레드별 PMU 쿼리 (CTE + top-N)
├── templates/
│   └── template.html        # 다크모드 HTML 템플릿
├── tests/
│   ├── test_trace_parser.py
│   ├── test_metric_calculator.py
│   ├── test_llm_analyzer.py
│   └── test_report_generator.py
├── output/                  # 생성된 리포트 출력
├── requirements.txt
└── work_plan.md             # 원본 요구사항
```

---

## 핵심 PMU 이벤트

ARM Cortex 프로세서 기준으로 다음 5개 하드웨어 이벤트를 수집·분석합니다:

| 이벤트 | Perfetto 이름 | 설명 |
|--------|---------------|------|
| `CPU_CYCLES` | `cpu-cycles` | 총 CPU 클럭 사이클 수 |
| `INST_RETIRED` | `instructions` | 완료된 명령어 수 |
| `STALL_FRONTEND` | `stall-cycles-frontend` | 프론트엔드 스톨 사이클 |
| `STALL_BACKEND` | `stall-cycles-backend` | 백엔드 스톨 사이클 |
| `BR_MIS_PRED_RETIRED` | `branch-misses` | 분기 예측 실패 수 |

### 파생 메트릭

| 메트릭 | 수식 | 비정상 기준 |
|--------|------|-------------|
| IPC | `INST_RETIRED / CPU_CYCLES` | < 0.5 (알고리즘), < 1.0 (제어) |
| Frontend Bound | `(STALL_FRONTEND / CPU_CYCLES) × 100%` | > 20% |
| Backend Bound | `(STALL_BACKEND / CPU_CYCLES) × 100%` | ≥ 50% |
| Bad Speculation | `(BR_MIS_PRED / INST_RETIRED) × 100%` | ≥ 10% |

---

## HTML 리포트 구조

생성되는 리포트는 3계층 구조입니다:

1. **Process-Level Summary** — 타겟 프로세스 전체의 PMU 합산 메트릭을 카드 형태로 표시
2. **Thread-Level Detail** — 상위 N개 스레드를 CPU Cycles 기준 랭킹 테이블로 표시
   - `backend_bound_pct ≥ 50%` → 🔴 붉은색 하이라이트
   - `bad_speculation_rate_pct ≥ 10%` → 🔴 붉은색 하이라이트
   - 스레드 유형 뱃지 (`algorithm` / `control`)
3. **AI Insights** — LLM 기반 성능 분석 및 최적화 권장사항

### 디자인 특징

- 🌙 다크 / 라이트 모드 자동 전환 (`prefers-color-scheme`)
- 📊 JavaScript 기반 컬럼 소팅
- 📱 모바일 반응형 레이아웃
- 🎨 Google Fonts (Inter, JetBrains Mono)
- ✨ CSS 페이드인 애니메이션

---

## SQL 쿼리 커스터마이징

`sql/` 디렉터리의 `.sql` 파일을 직접 수정하여 쿼리를 변경할 수 있습니다.

### 플레이스홀더

| 플레이스홀더 | 소스 | 설명 |
|-------------|------|------|
| `{process_filters}` | `config.yaml` → `analysis.process_filter` | SQL WHERE 조건 |
| `{min_cpu_cycles}` | `config.yaml` → `analysis.min_cpu_cycles` | 노이즈 임계값 |
| `{top_n}` | `config.yaml` → `analysis.top_n_threads` 또는 `--top-n` | 상위 스레드 수 |

### 새 쿼리 추가

1. `sql/my_query.sql` 파일 생성
2. `trace_parser.py`에서 `parser._load_sql("my_query")` 호출

---

## LLM 연동

현재 **stub 모드**로 동작하며, 회사용 OpenAI-compatible API로 교체 가능합니다.

### 실제 API 연동 방법

```yaml
# config.yaml
llm:
  api_url: "https://company-llm.internal/v1"
  api_key: "your-api-key"
  model: "gpt-4"
  stub_mode: false
```

또는 환경변수로:

```bash
export LLM_API_KEY="your-api-key"
export LLM_API_URL="https://company-llm.internal/v1"
```

---

## Perfetto 트레이스 수집

타겟 디바이스에서 PMU 카운터가 포함된 Perfetto 트레이스를 수집하는 예시:

```bash
# record_config.pbtx
data_sources {
  config {
    name: "linux.perf"
    perf_event_config {
      all_cpus: true
      sampling_frequency: 100
      timebase {
        counter: PERF_COUNT_HW_CPU_CYCLES
        name: "cpu-cycles"
      }
      followers {
        counter: PERF_COUNT_HW_INSTRUCTIONS
        name: "instructions"
      }
      followers {
        counter: PERF_COUNT_HW_STALLED_CYCLES_FRONTEND
        name: "stall-cycles-frontend"
      }
      followers {
        counter: PERF_COUNT_HW_STALLED_CYCLES_BACKEND
        name: "stall-cycles-backend"
      }
      followers {
        counter: PERF_COUNT_HW_BRANCH_MISSES
        name: "branch-misses"
      }
    }
  }
}
```

> ⚠️ 실제 이벤트 이름은 디바이스/커널에 따라 다를 수 있습니다. `COUNTER_NAME_MAP`으로 유연하게 매핑됩니다.

---

## 테스트

```bash
# 전체 테스트 실행
python -m pytest tests/ -v

# 특정 모듈만
python -m pytest tests/test_metric_calculator.py -v
```

현재 **59개 유닛 테스트**가 모든 모듈을 커버합니다.

---

## 기술 스택

| 구성 요소 | 기술 |
|-----------|------|
| 언어 | Python 3.9+ |
| 트레이스 파싱 | `perfetto` (Trace Processor Python API) |
| 데이터 처리 | `pandas`, `numpy` |
| 설정 관리 | `PyYAML` |
| 리포트 렌더링 | `Jinja2` |
| LLM 연동 | `openai` (OpenAI-compatible) |
| 테스트 | `pytest` |

---

## 라이선스

Internal Use Only
