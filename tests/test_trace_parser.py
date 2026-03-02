"""
test_trace_parser.py - TraceParser 모듈 유닛 테스트

Mock 데이터를 활용하여 TraceParser의 핵심 기능을 검증합니다.
"""

import os
import sys
import pytest
import pandas as pd

# 프로젝트 루트를 path에 추가
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from trace_parser import (
    COUNTER_NAME_MAP,
    EXPECTED_PMU_COLUMNS,
    TraceParser,
    generate_mock_process_data,
    generate_mock_thread_data,
    load_config,
    _deep_merge,
)


class TestLoadConfig:
    """config 로드 및 병합 테스트."""

    def test_default_config_loaded(self):
        """기본 설정이 올바르게 로드되는지 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        assert "trace_processor" in config
        assert "analysis" in config
        assert "llm" in config
        assert "sql" in config

    def test_default_values(self):
        """기본값이 올바르게 설정되는지 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        assert config["analysis"]["min_cpu_cycles"] == 10_000_000
        assert config["analysis"]["top_n_threads"] == 20
        assert config["llm"]["stub_mode"] is True

    def test_deep_merge(self):
        """딕셔너리 깊은 병합이 올바르게 동작하는지 확인."""
        base = {"a": {"x": 1, "y": 2}, "b": 3}
        override = {"a": {"y": 99, "z": 100}, "c": 4}
        result = _deep_merge(base, override)

        assert result["a"]["x"] == 1
        assert result["a"]["y"] == 99
        assert result["a"]["z"] == 100
        assert result["b"] == 3
        assert result["c"] == 4

    def test_env_var_override(self, monkeypatch):
        """환경변수가 config를 override하는지 확인."""
        monkeypatch.setenv("PERFETTO_TP_BIN", "/custom/tp_binary")
        monkeypatch.setenv("LLM_API_KEY", "test-key-123")

        config = load_config(config_path="__nonexistent__.yaml")
        assert config["trace_processor"]["binary_path"] == "/custom/tp_binary"
        assert config["llm"]["api_key"] == "test-key-123"


class TestCounterNameMap:
    """PMU 카운터 이름 매핑 테스트."""

    def test_linux_perf_names(self):
        """Linux perf 이벤트 이름이 올바르게 매핑되는지 확인."""
        assert COUNTER_NAME_MAP["cpu-cycles"] == "CPU_CYCLES"
        assert COUNTER_NAME_MAP["instructions"] == "INST_RETIRED"
        assert COUNTER_NAME_MAP["stall-cycles-frontend"] == "STALL_FRONTEND"
        assert COUNTER_NAME_MAP["stall-cycles-backend"] == "STALL_BACKEND"
        assert COUNTER_NAME_MAP["branch-misses"] == "BR_MIS_PRED_RETIRED"

    def test_standard_names(self):
        """표준 이벤트 이름이 자기 자신으로 매핑되는지 확인."""
        assert COUNTER_NAME_MAP["CPU_CYCLES"] == "CPU_CYCLES"
        assert COUNTER_NAME_MAP["INST_RETIRED"] == "INST_RETIRED"

    def test_expected_columns(self):
        """기대하는 PMU 컬럼이 5개인지 확인."""
        assert len(EXPECTED_PMU_COLUMNS) == 5


class TestTraceParser:
    """TraceParser 클래스 테스트."""

    def test_init(self):
        """초기화가 올바르게 되는지 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        parser = TraceParser(config)
        assert parser.tp is None
        assert parser.config is not None

    def test_load_nonexistent_file(self):
        """존재하지 않는 파일 로드 시 에러 발생 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        parser = TraceParser(config)
        with pytest.raises(FileNotFoundError):
            parser.load("nonexistent.pftrace")

    def test_build_process_filters(self):
        """프로세스 필터 SQL 조건문 생성 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        config["analysis"]["process_filter"] = ["%camera%", "%hal%"]
        parser = TraceParser(config)
        filters = parser._build_process_filters()
        assert "%camera%" in filters
        assert "%hal%" in filters
        assert "LOWER(p.name) LIKE" in filters
        assert " OR " in filters

    def test_load_sql_file(self):
        """SQL 파일 로드 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        # sql 디렉터리를 프로젝트 루트 기준으로 설정
        project_root = os.path.join(os.path.dirname(__file__), "..")
        config["sql"]["query_dir"] = os.path.join(project_root, "sql")

        parser = TraceParser(config)
        sql = parser._load_sql("pmu_by_thread")
        assert "thread_cycles" in sql
        assert "{process_filters}" in sql
        assert "{min_cpu_cycles}" in sql
        assert "{top_n}" in sql

    def test_load_sql_caching(self):
        """SQL 파일 캐싱 동작 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        project_root = os.path.join(os.path.dirname(__file__), "..")
        config["sql"]["query_dir"] = os.path.join(project_root, "sql")

        parser = TraceParser(config)
        sql1 = parser._load_sql("pmu_by_thread")
        sql2 = parser._load_sql("pmu_by_thread")
        assert sql1 is sql2  # 캐시에서 같은 객체 반환

    def test_load_sql_not_found(self):
        """존재하지 않는 SQL 파일 로드 시 에러 발생 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        parser = TraceParser(config)
        with pytest.raises(FileNotFoundError):
            parser._load_sql("nonexistent_query")

    def test_extract_without_load(self):
        """load() 없이 extract 호출 시 에러 발생 확인."""
        config = load_config(config_path="__nonexistent__.yaml")
        parser = TraceParser(config)
        with pytest.raises(RuntimeError, match="not loaded"):
            parser.extract_process_summary()


class TestMockData:
    """Mock 데이터 생성 테스트."""

    def test_mock_process_data_structure(self):
        """Mock 프로세스 데이터 구조 확인."""
        df = generate_mock_process_data()
        assert not df.empty
        assert "pid" in df.columns
        assert "process_name" in df.columns
        for col in EXPECTED_PMU_COLUMNS:
            assert col in df.columns

    def test_mock_process_data_values(self):
        """Mock 프로세스 데이터 값의 합리성 확인."""
        df = generate_mock_process_data()
        row = df.iloc[0]
        assert row["CPU_CYCLES"] > 0
        assert row["INST_RETIRED"] > 0

    def test_mock_thread_data_structure(self):
        """Mock 스레드 데이터 구조 확인."""
        df = generate_mock_thread_data(top_n=10)
        assert len(df) == 10
        assert "tid" in df.columns
        assert "thread_name" in df.columns
        for col in EXPECTED_PMU_COLUMNS:
            assert col in df.columns

    def test_mock_thread_data_sorted(self):
        """Mock 스레드 데이터가 CPU_CYCLES 내림차순 정렬인지 확인."""
        df = generate_mock_thread_data(top_n=15)
        cycles = df["CPU_CYCLES"].tolist()
        assert cycles == sorted(cycles, reverse=True)

    def test_mock_thread_data_top_n(self):
        """top_n 파라미터가 올바르게 동작하는지 확인."""
        df5 = generate_mock_thread_data(top_n=5)
        df10 = generate_mock_thread_data(top_n=10)
        assert len(df5) == 5
        assert len(df10) == 10

    def test_mock_thread_data_realistic_values(self):
        """Mock 데이터 값이 현실적인지 확인."""
        df = generate_mock_thread_data()
        for _, row in df.iterrows():
            assert row["CPU_CYCLES"] >= 10_000_000  # 최소 사이클 이상
            assert row["INST_RETIRED"] > 0
            assert row["STALL_FRONTEND"] >= 0
            assert row["STALL_BACKEND"] >= 0
            assert row["BR_MIS_PRED_RETIRED"] >= 0
