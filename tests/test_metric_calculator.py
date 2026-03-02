"""
test_metric_calculator.py - 메트릭 연산 모듈 유닛 테스트

Top-Down Level 1 메트릭 계산의 정확성과 예외 처리를 검증합니다.
"""

import os
import sys
import pytest
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from metric_calculator import (
    calculate_metrics,
    classify_thread,
    add_thread_classification,
    calculate_process_metrics,
)


def _make_sample_df(**overrides) -> pd.DataFrame:
    """테스트용 sample DataFrame 생성."""
    defaults = {
        "tid": [100, 200],
        "thread_name": ["ISP_Worker_0", "CamHAL_Main"],
        "CPU_CYCLES": [100_000_000, 50_000_000],
        "INST_RETIRED": [60_000_000, 55_000_000],
        "STALL_FRONTEND": [8_000_000, 10_000_000],
        "STALL_BACKEND": [55_000_000, 10_000_000],
        "BR_MIS_PRED_RETIRED": [1_200_000, 6_000_000],
    }
    defaults.update(overrides)
    return pd.DataFrame(defaults)


class TestCalculateMetrics:
    """calculate_metrics 함수 테스트."""

    def test_basic_calculation(self):
        """기본 메트릭 계산 정확성 확인."""
        df = _make_sample_df()
        result = calculate_metrics(df)

        # ISP_Worker_0: IPC = 60M / 100M = 0.6
        assert result.iloc[0]["ipc"] == 0.6
        # CamHAL_Main: IPC = 55M / 50M = 1.1
        assert result.iloc[1]["ipc"] == 1.1

    def test_frontend_bound(self):
        """Frontend Bound % 계산 확인."""
        df = _make_sample_df()
        result = calculate_metrics(df)

        # ISP_Worker_0: FE = (8M / 100M) * 100 = 8.0%
        assert result.iloc[0]["frontend_bound_pct"] == 8.0
        # CamHAL_Main: FE = (10M / 50M) * 100 = 20.0%
        assert result.iloc[1]["frontend_bound_pct"] == 20.0

    def test_backend_bound(self):
        """Backend Bound % 계산 확인."""
        df = _make_sample_df()
        result = calculate_metrics(df)

        # ISP_Worker_0: BE = (55M / 100M) * 100 = 55.0%
        assert result.iloc[0]["backend_bound_pct"] == 55.0
        # CamHAL_Main: BE = (10M / 50M) * 100 = 20.0%
        assert result.iloc[1]["backend_bound_pct"] == 20.0

    def test_bad_speculation(self):
        """Bad Speculation Rate % 계산 확인."""
        df = _make_sample_df()
        result = calculate_metrics(df)

        # ISP_Worker_0: BR = (1.2M / 60M) * 100 = 2.0%
        assert result.iloc[0]["bad_speculation_rate_pct"] == 2.0
        # CamHAL_Main: BR = (6M / 55M) * 100 ≈ 10.91%
        assert abs(result.iloc[1]["bad_speculation_rate_pct"] - 10.91) < 0.01

    def test_zero_cycles_division(self):
        """CPU_CYCLES = 0일 때 분모 0 예외 처리 확인."""
        df = _make_sample_df(CPU_CYCLES=[0, 50_000_000])
        result = calculate_metrics(df)

        assert result.iloc[0]["ipc"] == 0.0
        assert result.iloc[0]["frontend_bound_pct"] == 0.0
        assert result.iloc[0]["backend_bound_pct"] == 0.0

    def test_zero_instructions_division(self):
        """INST_RETIRED = 0일 때 분모 0 예외 처리 확인."""
        df = _make_sample_df(INST_RETIRED=[0, 55_000_000])
        result = calculate_metrics(df)

        assert result.iloc[0]["bad_speculation_rate_pct"] == 0.0

    def test_original_not_modified(self):
        """원본 DataFrame이 수정되지 않는지 확인."""
        df = _make_sample_df()
        original_cols = set(df.columns)
        _ = calculate_metrics(df)
        assert set(df.columns) == original_cols

    def test_missing_column_error(self):
        """필수 컬럼 누락 시 ValueError 발생 확인."""
        df = pd.DataFrame({"tid": [1], "CPU_CYCLES": [100]})
        with pytest.raises(ValueError, match="Missing required"):
            calculate_metrics(df)

    def test_rounding(self):
        """소수점 2자리 반올림 확인."""
        df = pd.DataFrame({
            "tid": [100],
            "thread_name": ["TestThread"],
            "CPU_CYCLES": [333_333],
            "INST_RETIRED": [100_000],
            "STALL_FRONTEND": [111_111],
            "STALL_BACKEND": [222_222],
            "BR_MIS_PRED_RETIRED": [3_333],
        })
        result = calculate_metrics(df)
        # 모든 메트릭이 소수점 2자리
        assert str(result.iloc[0]["ipc"]).count('.') <= 1
        assert result.iloc[0]["frontend_bound_pct"] == round(111_111 / 333_333 * 100, 2)


class TestClassifyThread:
    """classify_thread 함수 테스트."""

    def test_algorithm_threads(self):
        """알고리즘 스레드 분류 확인."""
        assert classify_thread("ISP_Worker_0") == "algorithm"
        assert classify_thread("FD_Detection") == "algorithm"
        assert classify_thread("NR_Processing") == "algorithm"
        assert classify_thread("HDR_Merge") == "algorithm"
        assert classify_thread("JPEG_Encoder") == "algorithm"

    def test_control_threads(self):
        """제어 스레드 분류 확인."""
        assert classify_thread("CamHAL_Main") == "control"
        assert classify_thread("RequestThread") == "control"
        assert classify_thread("CallbackProc") == "control"
        assert classify_thread("Sensor_Ctrl") == "control"
        assert classify_thread("Buffer_Mgr") == "control"

    def test_unknown_threads(self):
        """미분류 스레드 확인."""
        assert classify_thread("SomeRandomThread") == "unknown"
        assert classify_thread("") == "unknown"

    def test_case_insensitivity(self):
        """대소문자 무관 분류 확인."""
        assert classify_thread("isp_worker") == "algorithm"
        assert classify_thread("MAIN_THREAD") == "control"


class TestAddThreadClassification:
    """add_thread_classification 함수 테스트."""

    def test_classification_added(self):
        """thread_type 컬럼이 추가되는지 확인."""
        df = _make_sample_df()
        result = add_thread_classification(df)
        assert "thread_type" in result.columns
        assert result.iloc[0]["thread_type"] == "algorithm"  # ISP_Worker_0
        assert result.iloc[1]["thread_type"] == "control"  # CamHAL_Main

    def test_no_thread_name_column(self):
        """thread_name 컬럼 없을 때 skip 확인."""
        df = pd.DataFrame({"tid": [1, 2]})
        result = add_thread_classification(df)
        assert "thread_type" not in result.columns
