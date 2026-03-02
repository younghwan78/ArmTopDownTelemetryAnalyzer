"""
test_report_generator.py - HTML 리포트 생성 모듈 유닛 테스트

템플릿 렌더링, 조건부 하이라이트, 데이터 포맷팅을 검증합니다.
"""

import os
import sys
import tempfile
import pytest
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from report_generator import (
    generate_report,
    _format_number,
    _prepare_process_summary,
    _prepare_table_data,
)


def _sample_process_df() -> pd.DataFrame:
    """테스트용 프로세스 DataFrame."""
    return pd.DataFrame({
        "pid": [1000],
        "process_name": ["vendor.camera.provider@2.7-service"],
        "CPU_CYCLES": [2_500_000_000],
        "INST_RETIRED": [1_800_000_000],
        "STALL_FRONTEND": [250_000_000],
        "STALL_BACKEND": [900_000_000],
        "BR_MIS_PRED_RETIRED": [15_000_000],
        "ipc": [0.72],
        "frontend_bound_pct": [10.0],
        "backend_bound_pct": [36.0],
        "bad_speculation_rate_pct": [0.83],
    })


def _sample_thread_df() -> pd.DataFrame:
    """테스트용 스레드 DataFrame."""
    return pd.DataFrame({
        "tid": [1001, 1002, 1003],
        "thread_name": ["ISP_Worker_0", "FD_Detection", "CamHAL_Main"],
        "thread_type": ["algorithm", "algorithm", "control"],
        "CPU_CYCLES": [800_000_000, 450_000_000, 200_000_000],
        "INST_RETIRED": [400_000_000, 200_000_000, 220_000_000],
        "STALL_FRONTEND": [64_000_000, 22_500_000, 36_000_000],
        "STALL_BACKEND": [440_000_000, 279_000_000, 40_000_000],
        "BR_MIS_PRED_RETIRED": [8_000_000, 3_000_000, 18_700_000],
        "ipc": [0.5, 0.44, 1.1],
        "frontend_bound_pct": [8.0, 5.0, 18.0],
        "backend_bound_pct": [55.0, 62.0, 20.0],
        "bad_speculation_rate_pct": [2.0, 1.5, 8.5],
    })


class TestFormatNumber:
    """_format_number 함수 테스트."""

    def test_basic(self):
        assert _format_number(1234567890) == "1,234,567,890"

    def test_small(self):
        assert _format_number(42) == "42"

    def test_zero(self):
        assert _format_number(0) == "0"


class TestPrepareProcessSummary:
    """_prepare_process_summary 함수 테스트."""

    def test_normal(self):
        df = _sample_process_df()
        summary = _prepare_process_summary(df)
        assert summary["process_name"] == "vendor.camera.provider@2.7-service"
        assert summary["ipc"] == 0.72
        assert "," in summary["cpu_cycles_fmt"]

    def test_empty_df(self):
        summary = _prepare_process_summary(pd.DataFrame())
        assert summary["process_name"] == "N/A"
        assert summary["ipc"] == 0.0


class TestPrepareTableData:
    """_prepare_table_data 함수 테스트."""

    def test_correct_count(self):
        df = _sample_thread_df()
        records = _prepare_table_data(df)
        assert len(records) == 3

    def test_record_fields(self):
        df = _sample_thread_df()
        records = _prepare_table_data(df)
        r = records[0]
        assert "tid" in r
        assert "thread_name" in r
        assert "thread_type" in r
        assert "cpu_cycles_fmt" in r
        assert "ipc" in r
        assert "backend_bound_pct" in r

    def test_number_formatting(self):
        df = _sample_thread_df()
        records = _prepare_table_data(df)
        assert "," in records[0]["cpu_cycles_fmt"]


class TestGenerateReport:
    """generate_report 함수 테스트."""

    def test_html_file_created(self):
        """HTML 파일이 생성되는지 확인."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "test_report.html")
            result = generate_report(
                process_df=_sample_process_df(),
                thread_df=_sample_thread_df(),
                insights_html="<div>Test insights</div>",
                scenario_name="Test_Scenario",
                output_path=output_path,
            )
            assert os.path.exists(result)
            with open(result, "r", encoding="utf-8") as f:
                html = f.read()
            assert "Test_Scenario" in html

    def test_html_contains_process_summary(self):
        """HTML에 프로세스 요약이 포함되는지 확인."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "report.html")
            generate_report(
                process_df=_sample_process_df(),
                thread_df=_sample_thread_df(),
                insights_html="<div>Insights</div>",
                scenario_name="Test",
                output_path=output_path,
            )
            with open(output_path, "r", encoding="utf-8") as f:
                html = f.read()
            assert "Process-Level Summary" in html
            assert "vendor.camera.provider" in html

    def test_html_contains_thread_table(self):
        """HTML에 스레드 데이터가 포함되는지 확인."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "report.html")
            generate_report(
                process_df=_sample_process_df(),
                thread_df=_sample_thread_df(),
                insights_html="<div>Insights</div>",
                scenario_name="Test",
                output_path=output_path,
            )
            with open(output_path, "r", encoding="utf-8") as f:
                html = f.read()
            assert "ISP_Worker_0" in html
            assert "FD_Detection" in html
            assert "CamHAL_Main" in html

    def test_html_contains_insights(self):
        """HTML에 AI Insights가 포함되는지 확인."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "report.html")
            generate_report(
                process_df=_sample_process_df(),
                thread_df=_sample_thread_df(),
                insights_html="<div>Custom AI Analysis Result</div>",
                scenario_name="Test",
                output_path=output_path,
            )
            with open(output_path, "r", encoding="utf-8") as f:
                html = f.read()
            assert "Custom AI Analysis Result" in html

    def test_highlight_conditions_present(self):
        """조건부 하이라이트 CSS 클래스가 적용되는지 확인."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = os.path.join(tmpdir, "report.html")
            generate_report(
                process_df=_sample_process_df(),
                thread_df=_sample_thread_df(),
                insights_html="<div>Insights</div>",
                scenario_name="Test",
                output_path=output_path,
            )
            with open(output_path, "r", encoding="utf-8") as f:
                html = f.read()
            # ISP_Worker_0 has backend_bound=55%, FD_Detection=62% → cell-danger
            assert "cell-danger" in html
