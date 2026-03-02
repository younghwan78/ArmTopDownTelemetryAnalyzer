"""
test_llm_analyzer.py - LLM 분석 모듈 유닛 테스트

프롬프트 생성, JSON 직렬화, stub 모드 동작을 검증합니다.
"""

import json
import os
import sys
import pytest
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from llm_analyzer import (
    serialize_metrics,
    build_system_prompt,
    build_user_prompt,
    analyze,
)


def _make_sample_df() -> pd.DataFrame:
    """테스트용 DataFrame 생성."""
    return pd.DataFrame({
        "tid": [100, 200],
        "thread_name": ["ISP_Worker_0", "CamHAL_Main"],
        "thread_type": ["algorithm", "control"],
        "CPU_CYCLES": [100_000_000, 50_000_000],
        "INST_RETIRED": [60_000_000, 55_000_000],
        "STALL_FRONTEND": [8_000_000, 10_000_000],
        "STALL_BACKEND": [55_000_000, 10_000_000],
        "BR_MIS_PRED_RETIRED": [1_200_000, 6_000_000],
        "ipc": [0.6, 1.1],
        "frontend_bound_pct": [8.0, 20.0],
        "backend_bound_pct": [55.0, 20.0],
        "bad_speculation_rate_pct": [2.0, 10.91],
    })


class TestSerializeMetrics:
    """serialize_metrics 함수 테스트."""

    def test_valid_json(self):
        """JSON 직렬화가 유효한지 확인."""
        df = _make_sample_df()
        result = serialize_metrics(df)
        parsed = json.loads(result)
        assert isinstance(parsed, list)
        assert len(parsed) == 2

    def test_all_fields_present(self):
        """모든 필드가 JSON에 포함되는지 확인."""
        df = _make_sample_df()
        result = serialize_metrics(df)
        parsed = json.loads(result)
        record = parsed[0]
        assert "tid" in record
        assert "thread_name" in record
        assert "ipc" in record
        assert "backend_bound_pct" in record

    def test_unicode_preserved(self):
        """한국어 등 유니코드가 보존되는지 확인."""
        df = pd.DataFrame({"name": ["테스트_스레드"], "value": [123]})
        result = serialize_metrics(df)
        assert "테스트_스레드" in result


class TestBuildPrompts:
    """프롬프트 생성 함수 테스트."""

    def test_system_prompt_content(self):
        """시스템 프롬프트에 핵심 키워드가 포함되는지 확인."""
        prompt = build_system_prompt()
        assert "SoC" in prompt
        assert "ARM" in prompt
        assert "Camera HAL" in prompt
        assert "PMU" in prompt

    def test_user_prompt_contains_data(self):
        """사용자 프롬프트에 데이터가 포함되는지 확인."""
        json_data = '{"test": "data"}'
        prompt = build_user_prompt(json_data)
        assert '{"test": "data"}' in prompt
        assert "json" in prompt.lower()

    def test_user_prompt_analysis_requests(self):
        """분석 요청 항목이 포함되는지 확인."""
        prompt = build_user_prompt("{}")
        assert "스레드 성격" in prompt or "thread_type" in prompt
        assert "마이크로아키텍처" in prompt or "Backend Bound" in prompt
        assert "C++" in prompt
        assert "<div>" in prompt


class TestAnalyze:
    """analyze 함수 테스트."""

    def test_stub_mode_default(self):
        """기본 stub 모드에서 HTML 응답 반환 확인."""
        df = _make_sample_df()
        result = analyze(df)
        assert isinstance(result, str)
        assert len(result) > 0
        assert "<div" in result

    def test_stub_mode_explicit(self):
        """명시적 stub 모드 설정 확인."""
        df = _make_sample_df()
        result = analyze(df, config={"stub_mode": True})
        assert "stub" in result.lower() or "Stub" in result

    def test_stub_with_high_backend_bound(self):
        """Backend Bound가 높은 스레드가 있을 때 stub 응답에 반영되는지 확인."""
        df = _make_sample_df()
        result = analyze(df, config={"stub_mode": True})
        assert "Backend Bound" in result

    def test_stub_with_empty_df(self):
        """빈 DataFrame에서도 에러 없이 동작하는지 확인."""
        df = pd.DataFrame()
        result = analyze(df, config={"stub_mode": True})
        assert isinstance(result, str)
        assert len(result) > 0

    def test_no_api_key_uses_stub(self):
        """API 키 없이 stub으로 fallback하는지 확인."""
        df = _make_sample_df()
        result = analyze(df, config={"stub_mode": False, "api_key": None})
        assert isinstance(result, str)
