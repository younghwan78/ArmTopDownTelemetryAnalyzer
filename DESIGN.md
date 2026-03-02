# DESIGN — Perfetto CamSW Analyzer

Camera HAL 성능 진단 파이프라인의 소프트웨어 설계 문서입니다.

---

## 1. 아키텍처 개요

### 1.1 시스템 구조

```mermaid
flowchart TB
    subgraph Input
        A[".pftrace\nPerfetto Trace"]
        B["config.yaml\n환경 설정"]
        C["sql/*.sql\n외부 쿼리"]
    end

    subgraph Pipeline["main.py — 5-Stage Pipeline"]
        direction TB
        S1["Stage 1\ntrace_parser.py"]
        S2["Stage 2\nmetric_calculator.py"]
        S3["Stage 3\nllm_analyzer.py"]
        S4["Stage 4\nreport_generator.py"]
        S1 --> S2
        S2 --> S3
        S2 --> S4
        S3 --> S4
    end

    subgraph Output
        O1["output/report.html"]
    end

    A --> S1
    B --> S1
    C --> S1
    S4 --> O1
```

### 1.2 설계 원칙

| 원칙 | 적용 |
|------|------|
| **모듈 분리** | 5개 독립 모듈, 각각 단일 책임 |
| **설정 외부화** | `config.yaml` + 환경변수 + CLI 인자의 3-tier fallback |
| **쿼리 외부화** | SQL 파일을 코드에서 분리하여 비개발자도 쿼리 수정 가능 |
| **테스트 가능성** | Mock 데이터 생성기 내장, 모든 함수에 Type Hint + Docstring |
| **확장성** | LLM API 인터페이스 추상화, 카운터 이름 매핑 딕셔너리 |

---

## 2. 모듈 상세 설계

### 2.1 `trace_parser.py` — 데이터 추출 계층

**책임**: 설정 로드, Perfetto TraceProcessor 관리, SQL 실행, DataFrame 변환

```mermaid
classDiagram
    class TraceParser {
        -config: Dict
        -tp: TraceProcessor
        -_sql_cache: Dict[str, str]
        +__init__(config: Dict)
        +load(trace_path: str)
        +extract_process_summary() pd.DataFrame
        +extract_thread_pmu(top_n: int) pd.DataFrame
        +close()
        -_load_sql(query_name: str) str
        -_build_process_filters() str
        -_pivot_and_normalize(df, index_cols, ...) pd.DataFrame
    }

    class load_config {
        <<function>>
        +load_config(config_path: str) Dict
    }

    class MockGenerators {
        <<functions>>
        +generate_mock_process_data() pd.DataFrame
        +generate_mock_thread_data(top_n: int) pd.DataFrame
    }
```

#### 설정 로드 체인

```
┌──────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────┐
│ CLI 인자      │ →  │ 환경변수      │ →  │ config.yaml  │ →  │ 기본값    │
│ (최고 우선순위) │    │ PERFETTO_TP_ │    │              │    │ DEFAULT_ │
│              │    │ LLM_API_KEY  │    │              │    │ CONFIG   │
└──────────────┘    └──────────────┘    └──────────────┘    └──────────┘
```

`load_config()` 함수가 이 체인을 구현합니다:
1. `DEFAULT_CONFIG` 딕셔너리를 깊은 복사
2. `config.yaml`이 존재하면 `_deep_merge()`로 병합
3. 환경변수 (`PERFETTO_TP_BIN`, `LLM_API_KEY`, `LLM_API_URL`) 확인 및 override
4. CLI 인자는 `main.py`에서 반환된 config에 직접 적용

#### SQL 쿼리 로드 전략

```
TraceParser._load_sql("pmu_by_thread")
    ├── 캐시 확인 → Hit이면 즉시 반환
    ├── config["sql"]["query_dir"] 경로 결정 (상대→절대 변환)
    ├── sql/pmu_by_thread.sql 파일 읽기
    ├── 캐시에 저장
    └── SQL 문자열 반환

호출 시:
    sql_template.format(
        process_filters="LOWER(p.name) LIKE '%camera%' OR ...",
        min_cpu_cycles=10000000,
        top_n=20
    )
```

#### 카운터 이름 정규화

Perfetto 내부의 이벤트 이름은 트레이스 수집 설정에 따라 달라질 수 있습니다. `COUNTER_NAME_MAP`으로 다양한 이름을 표준 이름으로 매핑합니다:

```python
COUNTER_NAME_MAP = {
    "cpu-cycles": "CPU_CYCLES",        # Linux perf 표준
    "cycles": "CPU_CYCLES",            # 축약형
    "CPU_CYCLES": "CPU_CYCLES",        # 이미 표준
    "instructions": "INST_RETIRED",
    "stall-cycles-frontend": "STALL_FRONTEND",
    "stall-cycles-backend": "STALL_BACKEND",
    "branch-misses": "BR_MIS_PRED_RETIRED",
    # ... alias 추가 가능
}
```

#### DataFrame 변환 흐름

```
SQL 결과 (Long format)              Pivot 후 (Wide format)
┌─────┬──────────────┬──────────┐    ┌─────┬───────────┬───────────┬─────┐
│ tid │ counter_name │ total    │    │ tid │ thread    │ CPU_CYCLES│ ... │
├─────┼──────────────┼──────────┤    ├─────┼───────────┼───────────┼─────┤
│1001 │ cpu-cycles   │ 800M     │ →  │1001 │ ISP_Wk_0  │ 800M      │ ... │
│1001 │ instructions │ 400M     │    │1002 │ FD_Det    │ 450M      │ ... │
│1001 │ stall-be     │ 440M     │    └─────┴───────────┴───────────┴─────┘
│1002 │ cpu-cycles   │ 450M     │
│ ... │ ...          │ ...      │
└─────┴──────────────┴──────────┘
```

#### Mock 데이터 설계

`generate_mock_thread_data()`는 20개 Camera HAL 스레드 프로파일을 정의합니다:

| 스레드 그룹 | 예시 | 특징 |
|------------|------|------|
| **ISP 파이프라인** | ISP_Worker_0/1 | 높은 cycles, 높은 BE%, 낮은 IPC |
| **알고리즘** | 3A_Algo, FD, NR, HDR | 중간 cycles, 높은 BE%, 낮은 BR miss |
| **인코딩** | JPEG_Encoder | 높은 FE% (I-Cache pressure) |
| **제어** | CamHAL_Main, Request | 낮은 cycles, 높은 IPC, 높은 BR miss |
| **보조** | DumpThread, Sensor_Ctrl | 최소 cycles |

각 프로파일에 ±5% 랜덤 지터를 적용하여 현실적인 변동을 모사합니다.

---

### 2.2 `metric_calculator.py` — 메트릭 연산 계층

**책임**: Top-Down Level 1 파생 메트릭 계산, 스레드 분류

#### ARM Top-Down Level 1 모델

```
                    Total CPU Cycles
                         │
        ┌────────────────┼────────────────┐
        │                │                │
   Frontend Bound   Backend Bound    Retiring + Bad Spec
   (dispatch stall) (execute stall)
        │                │                │
   I-Cache Miss     Cache Miss       Branch Mispredict
   Branch Target    TLB Miss         Pipeline Flush
   Fetch Bubble     Exec Unit Full
```

#### 계산 로직

```python
# 안전한 분모 0 처리 (np.where)
ipc = np.where(cycles > 0, instructions / cycles, 0.0)
frontend_bound_pct = np.where(cycles > 0, (stall_fe / cycles) * 100, 0.0)
backend_bound_pct = np.where(cycles > 0, (stall_be / cycles) * 100, 0.0)
bad_speculation_pct = np.where(instructions > 0, (br_miss / instructions) * 100, 0.0)
```

**설계 결정**: `np.where()`를 사용하여 벡터화된 연산 + 분모 0 처리를 동시에 달성. pandas `mask()`보다 성능이 우수하고 의도가 명확합니다.

#### 스레드 분류 엔진

정규표현식 기반 2-tier 분류:

```
입력: thread_name
  │
  ├── _ALGORITHM_PATTERNS 매칭?
  │   (?i)(worker|algo|isp|fd|nr|hdr|jpeg|eis|tnr|remosaic|process|detect|merge|encode)
  │   → "algorithm"
  │
  ├── _CONTROL_PATTERNS 매칭?
  │   (?i)(main|ctrl|callback|request|result|config|mgr|manager|dump|sensor|flash|monitor)
  │   → "control"
  │
  └── 미매칭
      → "unknown"
```

**설계 결정**: 알고리즘 패턴을 먼저 검사합니다. 이는 `ISP_Worker_ProcessThread`와 같이 양쪽 키워드를 포함하는 스레드를 알고리즘으로 우선 분류하기 위함입니다 (Camera HAL에서는 알고리즘 스레드의 성능이 더 중요).

#### 불변성 보장

```python
result = df.copy()  # 원본 DataFrame을 절대 수정하지 않음
```

모든 metric 함수는 입력을 복사한 후 작업하여 side-effect를 방지합니다.

---

### 2.3 `llm_analyzer.py` — LLM 분석 계층

**책임**: 메트릭을 LLM에 전달하여 아키텍처 레벨 분석 인사이트 생성

#### 프롬프트 아키텍처

```
┌── System Prompt ──────────────────────────────────────┐
│ 역할: SoC 멀티미디어 SW 아키텍처 + ARM 성능 최적화 전문가  │
│ 분석 기준:                                             │
│   - IPC < 0.5: 심각                                   │
│   - Backend Bound > 50%: 메모리/실행 유닛 병목           │
│   - Frontend Bound > 20%: 명령어 페치 병목              │
│   - Bad Speculation > 5%: 분기 예측 실패 과다            │
│ 출력 포맷: HTML <div> 태그 내 삽입 가능                   │
└───────────────────────────────────────────────────────┘

┌── User Prompt ────────────────────────────────────────┐
│ 1. JSON 데이터 (serialized DataFrame)                  │
│ 2. 요청사항:                                           │
│    - 스레드 성격별 비정상 수치 지적                       │
│    - 마이크로아키텍처 관점 원인 분석                      │
│    - C++ 코드/메모리 구조 최적화 방향                     │
│    - CPU Cycles 기여도 우선순위 정리                     │
└───────────────────────────────────────────────────────┘
```

#### Stub 모드 동작

`stub_mode: true` (기본) 또는 API 키 미설정 시:

1. DataFrame의 실제 메트릭을 분석
2. `backend_bound_pct ≥ 50`, `bad_speculation_rate_pct ≥ 5`, `ipc < 0.5` 스레드 탐지
3. 탐지된 문제를 하드코딩된 HTML 템플릿에 삽입
4. 일반 권장사항 테이블 포함

**설계 결정**: 단순 placeholder가 아닌 데이터 기반 stub을 제공하여, API 없이도 유의미한 분석 결과를 제공합니다.

#### API 연동 인터페이스

```python
# 현재 (stub)
result = _generate_stub_response(df)

# 실제 연동 시 (config.yaml에서 stub_mode: false 설정)
client = OpenAI(api_key=api_key, base_url=api_url)  # 회사 엔드포인트
response = client.chat.completions.create(
    model=model,
    messages=[
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ],
    temperature=0.3,
    max_tokens=4096,
)
```

---

### 2.4 `report_generator.py` — 리포트 렌더링 계층

**책임**: Jinja2 템플릿에 데이터를 주입하여 HTML 파일 생성

#### 데이터 흐름

```
process_df (1 row)               thread_df (N rows)
     │                                │
     ▼                                ▼
_prepare_process_summary()      _prepare_table_data()
     │                                │
     ▼                                ▼
 process_summary: dict           thread_data: list[dict]
     │                                │
     └────────────┬───────────────────┘
                  │
                  ▼
         Jinja2 template.render(
             scenario_name,
             analysis_timestamp,
             process_summary,
             thread_data,
             thread_count,
             insights_html
         )
                  │
                  ▼
           output/report.html
```

#### 숫자 포맷팅

`_format_number()` 함수가 `1234567890` → `"1,234,567,890"` 변환을 담당합니다. 템플릿 내에서 직접 Jinja2 필터를 사용하지 않고, Python 측에서 포맷팅된 문자열을 전달하는 설계입니다.

**설계 결정**: 템플릿 복잡도를 최소화하고, 테스트를 Python 단에서 수행할 수 있도록 렌더링 전 데이터 변환을 완료합니다.

---

### 2.5 `templates/template.html` — 프레젠테이션 계층

#### CSS 설계 체계

```
:root (Dark Mode 기본)
├── --bg-primary: #0f1117      (배경)
├── --bg-card: #21242f         (카드)
├── --accent-blue: #5b8def     (강조)
├── --accent-red: #ff5252      (위험)
├── --accent-orange: #ff9800   (경고)
└── ...

@media (prefers-color-scheme: light)
├── --bg-primary: #f5f6fa      (밝은 배경으로 전환)
├── ...
```

#### 조건부 하이라이트 로직 (Jinja2)

```html
<!-- Backend Bound ≥ 50% → cell-danger (붉은색) -->
<td class="{% if row.backend_bound_pct >= 50 %}cell-danger
           {% elif row.backend_bound_pct > 35 %}cell-warning{% endif %}">

<!-- Bad Speculation ≥ 10% → cell-danger -->
<td class="{% if row.bad_speculation_rate_pct >= 10 %}cell-danger
           {% elif row.bad_speculation_rate_pct > 5 %}cell-warning{% endif %}">
```

#### JavaScript 테이블 소팅

```
click 이벤트 → 컬럼 인덱스 확인
    ├── 같은 컬럼 재클릭 → 정렬 방향 토글
    ├── 다른 컬럼 클릭 → 오름차순 리셋
    │
    ├── data-sort="number" → 숫자 파싱 후 비교
    └── data-sort="string" → 문자열 비교
    │
    └── DOM 행 재배치 + CSS 클래스 업데이트
```

---

### 2.6 `main.py` — 오케스트레이션 계층

**책임**: CLI 파싱, 5단계 파이프라인 실행, 에러 처리, 로깅

#### 파이프라인 실행 시퀀스

```mermaid
sequenceDiagram
    participant User
    participant Main as main.py
    participant Config as load_config
    participant Parser as TraceParser
    participant Metric as metric_calculator
    participant LLM as llm_analyzer
    participant Report as report_generator

    User->>Main: python main.py --mock
    Main->>Config: load_config()
    Config-->>Main: config dict

    alt --mock mode
        Main->>Main: generate_mock_data()
    else --trace mode
        Main->>Parser: TraceParser(config)
        Main->>Parser: load(trace_path)
        Main->>Parser: extract_process_summary()
        Parser-->>Main: process_df
        Main->>Parser: extract_thread_pmu(top_n)
        Parser-->>Main: thread_df
        Main->>Parser: close()
    end

    Main->>Metric: calculate_process_metrics(process_df)
    Metric-->>Main: process_df (with metrics)
    Main->>Metric: calculate_metrics(thread_df)
    Metric-->>Main: thread_df (with metrics)
    Main->>Metric: add_thread_classification(thread_df)
    Metric-->>Main: thread_df (with types)

    Main->>LLM: analyze(thread_df, config)
    LLM-->>Main: insights_html

    Main->>Report: generate_report(...)
    Report-->>Main: output_path

    Main-->>User: ✅ report.html
```

#### 에러 처리 전략

| 단계 | 에러 유형 | 처리 |
|------|----------|------|
| Config 로드 | 파일 없음 | WARNING 로그 후 기본값 사용 |
| 트레이스 로드 | 파일 없음 | `FileNotFoundError` → exit(1) |
| TP 초기화 | 바이너리 없음 | `RuntimeError` → exit(1) |
| SQL 로드 | 파일 없음 | `FileNotFoundError` → exit(1) |
| 메트릭 계산 | 컬럼 누락 | `ValueError` → exit(1) |
| LLM 호출 | API 실패 | 에러 로그 + stub 응답 fallback |
| 리포트 생성 | 디렉터리 없음 | 자동 생성 (`os.makedirs`) |

---

## 3. SQL 쿼리 설계

### 3.1 `sql/process_summary.sql`

프로세스 레벨 PMU 합산:

```sql
SELECT p.pid, p.name AS process_name, pct.name AS counter_name,
       SUM(c.value) AS total_value
FROM counter c
JOIN perf_counter_track pct ON c.track_id = pct.id
JOIN thread t ON pct.utid = t.id
JOIN process p ON t.upid = p.id
WHERE ({process_filters})
  AND pct.name IN ('cpu-cycles', 'instructions', ...)
GROUP BY p.pid, p.name, pct.name
```

### 3.2 `sql/pmu_by_thread.sql`

CTE 기반 스레드 랭킹:

```sql
WITH thread_cycles AS (
    -- 모든 타겟 스레드의 PMU 카운터 집계
    SELECT t.tid, t.name, pct.name, SUM(c.value)
    FROM ... WHERE ({process_filters}) GROUP BY ...
),
ranked_threads AS (
    -- cpu-cycles 기준 내림차순 랭킹 + min_cpu_cycles 필터
    SELECT tid, SUM(CASE WHEN counter = 'cpu-cycles' THEN val ELSE 0 END) AS cycle_sum
    FROM thread_cycles GROUP BY tid
    HAVING cycle_sum >= {min_cpu_cycles}
    ORDER BY cycle_sum DESC
    LIMIT {top_n}
)
-- 랭킹된 스레드의 전체 카운터 반환
SELECT tc.* FROM thread_cycles tc JOIN ranked_threads rt ON tc.tid = rt.tid
```

**설계 결정**: CTE를 사용하여 단일 쿼리로 필터링·랭킹·데이터 반환을 완료합니다. 서브쿼리 대비 가독성이 높고 SQLite (Perfetto TP 내부 엔진)에서 효율적입니다.

---

## 4. 데이터 모델

### 4.1 DataFrame 스키마

#### Process Summary DataFrame

| 컬럼 | 타입 | 설명 |
|------|------|------|
| `pid` | int64 | 프로세스 ID |
| `process_name` | str | 프로세스 이름 |
| `CPU_CYCLES` | int64 | 총 CPU 사이클 |
| `INST_RETIRED` | int64 | 총 완료 명령어 |
| `STALL_FRONTEND` | int64 | 프론트엔드 스톨 사이클 |
| `STALL_BACKEND` | int64 | 백엔드 스톨 사이클 |
| `BR_MIS_PRED_RETIRED` | int64 | 분기 예측 실패 수 |
| `ipc` | float64 | Instructions Per Cycle |
| `frontend_bound_pct` | float64 | Frontend Bound % |
| `backend_bound_pct` | float64 | Backend Bound % |
| `bad_speculation_rate_pct` | float64 | Bad Speculation Rate % |

#### Thread Detail DataFrame

위 컬럼 + 추가:

| 컬럼 | 타입 | 설명 |
|------|------|------|
| `tid` | int64 | 스레드 ID |
| `thread_name` | str | 스레드 이름 |
| `thread_type` | str | `"algorithm"` / `"control"` / `"unknown"` |

---

## 5. 확장 포인트

### 5.1 새 PMU 이벤트 추가

1. `COUNTER_NAME_MAP`에 매핑 추가
2. `EXPECTED_PMU_COLUMNS`에 컬럼명 추가
3. `sql/*.sql`에 이벤트 이름 추가
4. `metric_calculator.py`에 파생 메트릭 추가

### 5.2 새 SQL 쿼리 추가

1. `sql/new_query.sql` 파일 생성
2. `TraceParser._load_sql("new_query")` 호출
3. 필요한 플레이스홀더를 `format()`으로 치환

### 5.3 리포트 섹션 추가

1. `template.html`에 새 `<div class="section">` 추가
2. `report_generator.py`의 context에 데이터 추가
3. CSS 스타일 추가

### 5.4 LLM Provider 변경

`config.yaml`의 `llm` 섹션만 수정하면 OpenAI-compatible 엔드포인트로 전환 가능:

```yaml
llm:
  api_url: "https://new-provider.com/v1"
  api_key: "key"
  model: "model-name"
  stub_mode: false
```

---

## 6. 테스트 전략

### 6.1 테스트 분류

| 모듈 | 테스트 파일 | 테스트 수 | 커버리지 영역 |
|------|-----------|-----------|-------------|
| trace_parser | `test_trace_parser.py` | 16 | config 로드, 환경변수, SQL 로드, 필터 생성, mock 데이터 |
| metric_calculator | `test_metric_calculator.py` | 14 | 메트릭 계산, 분모 0, 불변성, 스레드 분류 |
| llm_analyzer | `test_llm_analyzer.py` | 10 | JSON 직렬화, 프롬프트, stub 동작 |
| report_generator | `test_report_generator.py` | 11 | HTML 생성, 콘텐츠 검증, 하이라이트 |
| **합계** | | **59** | |

### 6.2 Mock 기반 E2E 테스트

```bash
python main.py --mock --scenario "Test" --top-n 15
```

이 명령은 실제 Perfetto 트레이스 없이 전체 파이프라인을 검증합니다:
- Mock 데이터 생성 → 메트릭 계산 → Stub LLM → HTML 리포트 출력

---

## 7. 의존성 그래프

```mermaid
graph LR
    main.py --> trace_parser.py
    main.py --> metric_calculator.py
    main.py --> llm_analyzer.py
    main.py --> report_generator.py

    trace_parser.py --> config.yaml
    trace_parser.py --> sql/*.sql
    trace_parser.py -.-> perfetto

    metric_calculator.py --> numpy
    metric_calculator.py --> pandas

    llm_analyzer.py -.-> openai

    report_generator.py --> templates/template.html
    report_generator.py --> jinja2

    style perfetto stroke-dasharray: 5 5
    style openai stroke-dasharray: 5 5
```

실선: 필수 의존성, 점선: 선택적 의존성 (Mock 모드에서 불필요)
