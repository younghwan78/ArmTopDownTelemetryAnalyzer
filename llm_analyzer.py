"""
llm_analyzer.py - LLM 인사이트 생성 모듈

PMU 메트릭 데이터를 LLM API에 전달하여 아키텍처 레벨의
성능 분석 인사이트를 HTML 포맷으로 생성합니다.

OpenAI-compatible API 인터페이스로 구현되어 있으며,
현재는 stub 모드로 동작합니다. 회사용 엔드포인트로 교체 가능.
"""

import json
import logging
from typing import Any, Dict, Optional

import pandas as pd

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """당신은 SoC 멀티미디어 소프트웨어 아키텍처 및 ARM 프로세서 성능 최적화 전문가입니다.
Camera HAL 스레드의 PMU 지표를 분석하여 병목 원인과 해결책을 제시합니다.

분석 시 다음 기준을 적용하세요:
- IPC < 0.5: 심각한 성능 저하 (예상값: 알고리즘 스레드 0.5-1.0, 제어 스레드 1.0-2.0)
- Backend Bound > 50%: 메모리/실행 유닛 병목 (Cache Miss, TLB Miss, 실행 유닛 경합 등)
- Frontend Bound > 20%: 명령어 페치 병목 (I-Cache Miss, 분기 예측 실패 등)
- Bad Speculation > 5%: 분기 예측 실패율 과다

결과는 HTML <div> 태그 내에 삽입할 수 있는 포맷으로 반환하세요.
한국어로 작성하되, 기술 용어는 영문 병기하세요."""


def serialize_metrics(df: pd.DataFrame) -> str:
    """DataFrame을 LLM API 입력용 JSON 문자열로 직렬화합니다.

    Args:
        df: 메트릭이 계산된 DataFrame.

    Returns:
        JSON 형식 문자열.
    """
    # 숫자를 보기 쉽게 포맷팅
    records = df.to_dict(orient="records")
    return json.dumps(records, indent=2, ensure_ascii=False, default=str)


def build_system_prompt() -> str:
    """시스템 프롬프트를 반환합니다.

    Returns:
        시스템 프롬프트 문자열.
    """
    return SYSTEM_PROMPT


def build_user_prompt(json_data: str) -> str:
    """사용자 프롬프트를 생성합니다.

    Args:
        json_data: serialize_metrics()로 생성된 JSON 데이터.

    Returns:
        사용자 프롬프트 문자열.
    """
    return f"""다음은 Android Camera HAL 프로세스의 스레드별 ARM PMU 성능 카운터 데이터입니다.

## 데이터
```json
{json_data}
```

## 분석 요청
1. **스레드 성격별 분석**: 각 스레드의 이름과 thread_type(algorithm/control)에 따라 비정상적인 수치를 지적하세요.
   - 알고리즘 스레드 (ISP, NR, FD, HDR 등): IPC, Backend Bound에 주목
   - 제어 스레드 (Main, Request, Callback 등): Bad Speculation, Frontend Bound에 주목

2. **마이크로아키텍처 관점 원인 분석**: 각 병목의 가능한 원인을 제시하세요.
   - Backend Bound 과다: L1/L2 Cache Miss, TLB Miss, 메모리 대역폭 포화
   - Frontend Bound 과다: I-Cache Miss, 코드 크기 과다, 분기 밀도
   - Bad Speculation 과다: 간접 분기, 가상 함수 호출, switch-case 패턴

3. **C++ 코드 및 메모리 구조 최적화 방향**: 구체적으로 제시하세요.
   - 예: 데이터 구조 AoS→SoA 변환, 루프 타일링, prefetch 삽입
   - 예: 분기 예측 친화적 코드 구조, PGO 적용 등

4. **우선순위 정리**: CPU Cycles 기여도가 높은 스레드부터 우선 분석하세요.

결과는 HTML의 <div> 태그 내부에 바로 삽입할 수 있는 HTML 포맷으로 반환하세요.
<h3>, <p>, <ul>, <li>, <code>, <strong>, <table> 태그를 사용하세요."""


def analyze(
    df: pd.DataFrame,
    config: Optional[Dict[str, Any]] = None,
) -> str:
    """LLM API를 호출하여 성능 분석 인사이트를 생성합니다.

    현재 stub_mode=True (기본값)에서는 하드코딩된 예시 응답을 반환합니다.
    실제 API 연동 시 openai 라이브러리를 통해 호출합니다.

    Args:
        df: 메트릭이 계산된 DataFrame (thread_type 포함).
        config: LLM 설정 딕셔너리 (config.yaml의 llm 섹션).

    Returns:
        HTML 포맷의 분석 인사이트 문자열.
    """
    if config is None:
        config = {}

    stub_mode = config.get("stub_mode", True)
    api_key = config.get("api_key")
    api_url = config.get("api_url")
    model = config.get("model", "gpt-4")

    json_data = serialize_metrics(df)
    system_prompt = build_system_prompt()
    user_prompt = build_user_prompt(json_data)

    if not stub_mode and api_key:
        return _call_llm_api(system_prompt, user_prompt, api_key, api_url, model)
    else:
        logger.info("LLM stub mode: returning example analysis HTML")
        return _generate_stub_response(df)


def _call_llm_api(
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    api_url: Optional[str],
    model: str,
) -> str:
    """OpenAI-compatible API를 호출합니다.

    Args:
        system_prompt: 시스템 프롬프트.
        user_prompt: 사용자 프롬프트.
        api_key: API 인증 키.
        api_url: API 엔드포인트 URL (None이면 OpenAI 기본).
        model: 모델명.

    Returns:
        LLM 응답 텍스트.
    """
    try:
        from openai import OpenAI

        client_kwargs: Dict[str, Any] = {"api_key": api_key}
        if api_url:
            client_kwargs["base_url"] = api_url

        client = OpenAI(**client_kwargs)

        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,
            max_tokens=4096,
        )

        result = response.choices[0].message.content
        logger.info("LLM API response received (%d chars)", len(result))
        return result

    except ImportError:
        logger.error("openai package not installed. Run: pip install openai")
        return _generate_stub_response(pd.DataFrame())
    except Exception as e:
        logger.error("LLM API call failed: %s", e)
        return f'<div class="error"><p>LLM API 호출 실패: {e}</p></div>'


def _generate_stub_response(df: pd.DataFrame) -> str:
    """Stub 모드에서 데이터 기반의 예시 분석 HTML을 생성합니다.

    Args:
        df: 메트릭이 계산된 DataFrame.

    Returns:
        HTML 포맷의 stub 분석 결과.
    """
    # 데이터가 있으면 간단한 분석 수행
    highlights = []

    if not df.empty and "backend_bound_pct" in df.columns:
        high_be = df[df["backend_bound_pct"] >= 50]
        if not high_be.empty:
            thread_names = ", ".join(high_be["thread_name"].tolist()[:5])
            highlights.append(
                f'<li><strong>Backend Bound 과다 스레드:</strong> {thread_names} '
                f'— 메모리 접근 패턴 최적화 필요 (Cache-friendly 데이터 구조, prefetch 적용)</li>'
            )

        high_bs = df[df["bad_speculation_rate_pct"] >= 5] if "bad_speculation_rate_pct" in df.columns else pd.DataFrame()
        if not high_bs.empty:
            thread_names = ", ".join(high_bs["thread_name"].tolist()[:5])
            highlights.append(
                f'<li><strong>Bad Speculation 과다 스레드:</strong> {thread_names} '
                f'— 분기 예측 친화적 코드 구조로 리팩토링 필요 (가상 함수 최소화, switch→lookup table)</li>'
            )

        low_ipc = df[df["ipc"] < 0.5] if "ipc" in df.columns else pd.DataFrame()
        if not low_ipc.empty:
            thread_names = ", ".join(low_ipc["thread_name"].tolist()[:5])
            highlights.append(
                f'<li><strong>Low IPC 스레드:</strong> {thread_names} '
                f'— 파이프라인 효율이 낮음, 메모리 레이턴시 또는 실행 유닛 병목 의심</li>'
            )

    highlight_html = "\n".join(highlights) if highlights else '<li>분석할 데이터가 부족합니다.</li>'

    return f"""<div class="ai-insights-content">
    <h3>🔍 성능 분석 요약 (Stub Mode)</h3>
    <p class="stub-notice">⚠️ 이 분석은 stub 모드에서 자동 생성된 예시입니다. 
    실제 LLM API 연동 시 더 깊이 있는 분석이 제공됩니다.</p>

    <h4>주요 발견사항</h4>
    <ul>
        {highlight_html}
    </ul>

    <h4>일반 권장사항</h4>
    <table class="recommendation-table">
        <thead>
            <tr>
                <th>병목 유형</th>
                <th>가능한 원인</th>
                <th>최적화 방향</th>
            </tr>
        </thead>
        <tbody>
            <tr>
                <td>Backend Bound 과다</td>
                <td>L1/L2 Cache Miss, TLB Miss</td>
                <td>AoS→SoA 변환, 루프 타일링, __builtin_prefetch</td>
            </tr>
            <tr>
                <td>Frontend Bound 과다</td>
                <td>I-Cache Miss, 코드 비대</td>
                <td>Hot path 인라이닝, PGO, LTO 적용</td>
            </tr>
            <tr>
                <td>Bad Speculation 과다</td>
                <td>가상 함수, switch-case</td>
                <td>CRTP 패턴, lookup table, __builtin_expect</td>
            </tr>
            <tr>
                <td>Low IPC</td>
                <td>복합 병목</td>
                <td>SIMD(NEON) 벡터화, 메모리 정렬 최적화</td>
            </tr>
        </tbody>
    </table>
</div>"""
