# 프로젝트 요약: Android Camera HAL 성능 진단 자동화 파이프라인 (Track 1)

## 1. 프로젝트 개요
Android 기기에서 동작하는 Camera HAL 프로세스의 스레드별 성능을 분석하고, ARM Top-Down Microarchitecture (Level 1) 기반의 진단 리포트를 자동으로 생성하는 파이프라인을 구축한다. Perfetto 기반으로 수집된 트레이스 데이터를 분석하고, LLM API를 활용해 아키텍처 레벨의 최적화 인사이트가 포함된 HTML 리포트를 생성하는 것이 최종 목표다.

## 2. 기술 스택 및 라이브러리
* **언어:** Python 3.9+
* **핵심 라이브러리:**
    * `perfetto` (Trace Processor API 활용하여 SQL로 트레이스 파싱)
    * `pandas` (데이터 가공 및 메트릭 계산)
    * `jinja2` (HTML 리포트 템플릿 렌더링)
    * `google-generativeai` 또는 `anthropic` (LLM API 연동)
* **입력 데이터:** Perfetto Trace 파일 (`.pftrace`)
* **출력 데이터:** HTML 리포트 파일 (`report.html`)

## 3. 핵심 수집 PMU 이벤트 (ARM Cortex 기준)
1.  `CPU_CYCLES` (0x0011)
2.  `INST_RETIRED` (0x0008)
3.  `STALL_FRONTEND` (0x0023)
4.  `STALL_BACKEND` (0x0024)
5.  `BR_MIS_PRED_RETIRED` (0x0022)

## 4. 단계별 구현 지시사항 (AI를 위한 Task List)

### Phase 1: Perfetto 데이터 추출 모듈 구현 (`trace_parser.py`)
1. `perfetto.trace_processor.TraceProcessor`를 사용하여 `.pftrace` 파일을 로드하는 클래스를 작성해라.
2. 다음 요구사항을 만족하는 SQL 쿼리를 작성하여 스레드별 PMU 데이터를 추출해라.
    * 타겟 프로세스: 이름에 `camera` 또는 `hal`이 포함된 프로세스.
    * 스레드 정보: `thread.tid`, `thread.name`
    * 집계: 각 스레드별로 위 5개의 PMU 이벤트 값을 `SUM()`으로 집계.
    * 필터링: 노이즈 제거를 위해 `CPU_CYCLES`의 합계가 10,000,000 이상인 스레드만 결과에 포함.
3. 쿼리 결과를 Pandas DataFrame으로 반환하도록 구현해라.

### Phase 2: 메트릭 연산 모듈 구현 (`metric_calculator.py`)
Phase 1에서 넘겨받은 DataFrame에 다음 파생 변수(Metric) 컬럼을 추가해라. (분모가 0인 경우 예외 처리 필수)
1.  `ipc` = `INST_RETIRED / CPU_CYCLES`
2.  `frontend_bound_pct` = `(STALL_FRONTEND / CPU_CYCLES) * 100`
3.  `backend_bound_pct` = `(STALL_BACKEND / CPU_CYCLES) * 100`
4.  `bad_speculation_rate_pct` = `(BR_MIS_PRED_RETIRED / INST_RETIRED) * 100`

### Phase 3: LLM 인사이트 생성 모듈 구현 (`llm_analyzer.py`)
1. 생성된 DataFrame을 JSON 포맷으로 직렬화하는 함수를 작성해라.
2. LLM API(Gemini 또는 Claude)를 호출하는 함수를 작성해라.
3. **System Prompt 설정:** "당신은 SoC 멀티미디어 소프트웨어 아키텍처 및 ARM 프로세서 성능 최적화 전문가입니다. Camera HAL 스레드의 PMU 지표를 분석하여 병목 원인과 해결책을 제시합니다."
4. **User Prompt 설정:** JSON 데이터를 전달하고, 스레드 성격(제어 vs 알고리즘)에 따른 비정상 수치 지적, 마이크로아키텍처 관점의 원인(예: Cache Miss, 분기 예측 실패), 구체적인 C++ 코드 또는 메모리 구조 최적화 방향을 작성하도록 지시해라. 결과를 HTML의 `<div>` 태그 내부에 바로 삽입할 수 있는 포맷으로 반환하도록 강제해라.
5. LLM API는 아직 실제 호출은 하지마. 나중에 회사용으로 변경할거고, 회사용은 openai API를 지원해

### Phase 4: HTML 리포트 렌더링 구현 (`report_generator.py`)
1. Jinja2를 사용하여 HTML 템플릿(`template.html`)을 렌더링하는 함수를 작성해라.
2. HTML 템플릿 구조:
    * **Header:** 시나리오 이름, 분석 일시.
    * **Data Table:** DataFrame의 내용을 표 형태로 출력. (단, `backend_bound_pct`가 50 이상이거나 `bad_speculation_rate_pct`가 10 이상인 셀의 배경색을 옅은 붉은색으로 하이라이트 하는 CSS 포함).
    * **AI Insights:** Phase 3에서 생성된 LLM 분석 텍스트를 삽입하는 영역.

### Phase 5: 메인 파이프라인 스크립트 (`main.py`)
위 4개의 모듈을 순차적으로 실행하는 CLI 진입점을 작성해라. (인자로 트레이스 파일 경로를 받도록 `argparse` 사용).

## 5. 예외 및 주의사항
* Perfetto Trace Processor가 로컬 환경의 바이너리를 제대로 다운로드/실행할 수 있도록 환경 설정을 고려해 코드를 작성할 것.
* 모든 코드는 모듈화가 잘 되어 있어야 하며, 각 함수에는 명확한 Type Hinting과 Docstring을 포함할 것.