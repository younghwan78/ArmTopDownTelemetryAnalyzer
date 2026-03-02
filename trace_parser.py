"""
trace_parser.py - Perfetto 트레이스 데이터 추출 모듈

Perfetto Trace Processor API를 사용하여 .pftrace 파일에서
스레드별 PMU (Performance Monitoring Unit) 카운터 데이터를 추출합니다.

SQL 쿼리는 sql/ 디렉터리의 외부 파일에서 로드하여
코드 수정 없이 쿼리를 변경/추가할 수 있습니다.
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import numpy as np
import yaml

logger = logging.getLogger(__name__)

# Perfetto 내부 이벤트 이름 → 표준 컬럼명 매핑
# 실제 트레이스 파일에 따라 이벤트 이름이 다를 수 있어 매핑으로 유연하게 대응
COUNTER_NAME_MAP: Dict[str, str] = {
    "cpu-cycles": "CPU_CYCLES",
    "cycles": "CPU_CYCLES",
    "CPU_CYCLES": "CPU_CYCLES",
    "instructions": "INST_RETIRED",
    "INST_RETIRED": "INST_RETIRED",
    "stall-cycles-frontend": "STALL_FRONTEND",
    "STALL_FRONTEND": "STALL_FRONTEND",
    "stall-cycles-backend": "STALL_BACKEND",
    "STALL_BACKEND": "STALL_BACKEND",
    "branch-misses": "BR_MIS_PRED_RETIRED",
    "BR_MIS_PRED_RETIRED": "BR_MIS_PRED_RETIRED",
}

# 기대하는 표준 PMU 컬럼 목록
EXPECTED_PMU_COLUMNS: List[str] = [
    "CPU_CYCLES",
    "INST_RETIRED",
    "STALL_FRONTEND",
    "STALL_BACKEND",
    "BR_MIS_PRED_RETIRED",
]

# 기본 설정값
DEFAULT_CONFIG: Dict[str, Any] = {
    "trace_processor": {
        "binary_path": None,
        "timeout_seconds": 60,
    },
    "analysis": {
        "process_filter": ["%camera%", "%hal%"],
        "min_cpu_cycles": 10_000_000,
        "top_n_threads": 20,
        "ranking_metric": "CPU_CYCLES",
    },
    "llm": {
        "api_url": None,
        "api_key": None,
        "model": "gpt-4",
        "stub_mode": True,
    },
    "sql": {
        "query_dir": "sql",
    },
}


def load_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """config.yaml 로드 및 기본값 병합.

    우선순위: CLI 인자 → 환경변수 → config.yaml → 기본값

    Args:
        config_path: config.yaml 파일 경로. None이면 기본 경로 사용.

    Returns:
        병합된 설정 딕셔너리.
    """
    config = _deep_copy_dict(DEFAULT_CONFIG)

    # config.yaml 로드
    if config_path is None:
        config_path = os.path.join(os.path.dirname(__file__), "config.yaml")

    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            file_config = yaml.safe_load(f) or {}
        config = _deep_merge(config, file_config)
        logger.info("Loaded config from: %s", config_path)
    else:
        logger.warning("Config file not found: %s, using defaults", config_path)

    # 환경변수 override
    env_tp_bin = os.environ.get("PERFETTO_TP_BIN")
    if env_tp_bin:
        config["trace_processor"]["binary_path"] = env_tp_bin

    env_api_key = os.environ.get("LLM_API_KEY")
    if env_api_key:
        config["llm"]["api_key"] = env_api_key

    env_api_url = os.environ.get("LLM_API_URL")
    if env_api_url:
        config["llm"]["api_url"] = env_api_url

    return config


def _deep_copy_dict(d: Dict) -> Dict:
    """딕셔너리 깊은 복사."""
    result = {}
    for key, value in d.items():
        if isinstance(value, dict):
            result[key] = _deep_copy_dict(value)
        elif isinstance(value, list):
            result[key] = value.copy()
        else:
            result[key] = value
    return result


def _deep_merge(base: Dict, override: Dict) -> Dict:
    """딕셔너리 깊은 병합 (override가 base를 덮어씀)."""
    result = _deep_copy_dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class TraceParser:
    """Perfetto .pftrace 파일에서 PMU 데이터를 추출하는 파서.

    Attributes:
        config: 병합된 설정 딕셔너리.
        tp: Perfetto TraceProcessor 인스턴스.
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        """TraceParser 초기화.

        Args:
            config: load_config()로 생성된 설정 딕셔너리.
        """
        self.config = config
        self.tp = None
        self._sql_cache: Dict[str, str] = {}

    def load(self, trace_path: str) -> None:
        """Perfetto 트레이스 파일을 로드합니다.

        Args:
            trace_path: .pftrace 파일 경로.

        Raises:
            FileNotFoundError: 트레이스 파일이 존재하지 않을 때.
            RuntimeError: TraceProcessor 초기화 실패 시.
        """
        if not os.path.exists(trace_path):
            raise FileNotFoundError(f"Trace file not found: {trace_path}")

        try:
            from perfetto.trace_processor import TraceProcessor

            tp_config = self.config.get("trace_processor", {})
            bin_path = tp_config.get("binary_path")

            kwargs: Dict[str, Any] = {"file_path": trace_path}
            if bin_path:
                kwargs["bin_path"] = bin_path

            self.tp = TraceProcessor(**kwargs)
            logger.info("Loaded trace: %s", trace_path)

        except ImportError:
            raise RuntimeError(
                "perfetto package not installed. Run: pip install perfetto"
            )
        except Exception as e:
            raise RuntimeError(f"Failed to initialize TraceProcessor: {e}")

    def _load_sql(self, query_name: str) -> str:
        """sql/ 디렉터리에서 .sql 파일을 로드합니다.

        Args:
            query_name: SQL 파일 이름 (확장자 제외).

        Returns:
            SQL 쿼리 문자열.

        Raises:
            FileNotFoundError: SQL 파일이 존재하지 않을 때.
        """
        if query_name in self._sql_cache:
            return self._sql_cache[query_name]

        sql_dir = self.config.get("sql", {}).get("query_dir", "sql")
        # 절대 경로가 아니면 프로젝트 루트 기준
        if not os.path.isabs(sql_dir):
            sql_dir = os.path.join(os.path.dirname(__file__), sql_dir)

        sql_path = os.path.join(sql_dir, f"{query_name}.sql")
        if not os.path.exists(sql_path):
            raise FileNotFoundError(f"SQL file not found: {sql_path}")

        with open(sql_path, "r", encoding="utf-8") as f:
            sql = f.read()

        self._sql_cache[query_name] = sql
        logger.debug("Loaded SQL: %s", sql_path)
        return sql

    def _build_process_filters(self) -> str:
        """config의 process_filter 리스트를 SQL WHERE 조건으로 변환.

        Returns:
            SQL 조건문 문자열, 예: "LOWER(p.name) LIKE '%camera%' OR LOWER(p.name) LIKE '%hal%'"
        """
        filters = self.config.get("analysis", {}).get(
            "process_filter", ["%camera%", "%hal%"]
        )
        conditions = [f"LOWER(p.name) LIKE '{f.lower()}'" for f in filters]
        return " OR ".join(conditions)

    def extract_process_summary(self) -> pd.DataFrame:
        """프로세스 레벨 PMU 요약을 추출합니다.

        Returns:
            프로세스별 PMU 카운터 합산 DataFrame (wide format).
            컬럼: pid, process_name, CPU_CYCLES, INST_RETIRED, ...
        """
        if self.tp is None:
            raise RuntimeError("TraceProcessor not loaded. Call load() first.")

        sql_template = self._load_sql("process_summary")
        sql = sql_template.format(process_filters=self._build_process_filters())

        logger.info("Executing process summary query...")
        result = self.tp.query(sql)
        df = result.as_pandas_dataframe()

        if df.empty:
            logger.warning("No process-level PMU data found for target processes.")
            return pd.DataFrame()

        return self._pivot_and_normalize(
            df,
            index_cols=["pid", "process_name"],
            counter_col="counter_name",
            value_col="total_value",
        )

    def extract_thread_pmu(self, top_n: Optional[int] = None) -> pd.DataFrame:
        """스레드별 PMU 데이터를 추출합니다 (상위 N개).

        Args:
            top_n: 분석할 상위 스레드 수. None이면 config 값 사용.

        Returns:
            스레드별 PMU 카운터 DataFrame (wide format, CPU_CYCLES 내림차순).
            컬럼: tid, thread_name, CPU_CYCLES, INST_RETIRED, ...
        """
        if self.tp is None:
            raise RuntimeError("TraceProcessor not loaded. Call load() first.")

        analysis = self.config.get("analysis", {})
        if top_n is None:
            top_n = analysis.get("top_n_threads", 20)
        min_cycles = analysis.get("min_cpu_cycles", 10_000_000)

        sql_template = self._load_sql("pmu_by_thread")
        sql = sql_template.format(
            process_filters=self._build_process_filters(),
            min_cpu_cycles=min_cycles,
            top_n=top_n,
        )

        logger.info(
            "Executing thread PMU query (top_n=%d, min_cycles=%d)...",
            top_n,
            min_cycles,
        )
        result = self.tp.query(sql)
        df = result.as_pandas_dataframe()

        if df.empty:
            logger.warning("No thread-level PMU data found.")
            return pd.DataFrame()

        pivoted = self._pivot_and_normalize(
            df,
            index_cols=["tid", "thread_name"],
            counter_col="counter_name",
            value_col="total_value",
        )

        # CPU_CYCLES 내림차순 정렬
        if "CPU_CYCLES" in pivoted.columns:
            pivoted = pivoted.sort_values("CPU_CYCLES", ascending=False).reset_index(
                drop=True
            )

        return pivoted

    def _pivot_and_normalize(
        self,
        df: pd.DataFrame,
        index_cols: List[str],
        counter_col: str,
        value_col: str,
    ) -> pd.DataFrame:
        """Long format DataFrame을 Wide format으로 피벗하고 컬럼명을 표준화.

        Args:
            df: Long format DataFrame.
            index_cols: 피벗 인덱스 컬럼 목록.
            counter_col: 카운터 이름 컬럼.
            value_col: 값 컬럼.

        Returns:
            Wide format DataFrame (표준 PMU 컬럼명).
        """
        # 카운터 이름을 표준 이름으로 매핑
        df = df.copy()
        df[counter_col] = df[counter_col].map(
            lambda x: COUNTER_NAME_MAP.get(x, x)
        )

        # 피벗
        pivoted = df.pivot_table(
            index=index_cols,
            columns=counter_col,
            values=value_col,
            aggfunc="sum",
        ).reset_index()

        # 컬럼 이름 정리 (MultiIndex 해제)
        pivoted.columns.name = None

        # 누락된 PMU 컬럼을 0으로 채움
        for col in EXPECTED_PMU_COLUMNS:
            if col not in pivoted.columns:
                logger.warning("Missing PMU counter: %s (filled with 0)", col)
                pivoted[col] = 0

        # 정수형 변환
        for col in EXPECTED_PMU_COLUMNS:
            pivoted[col] = pivoted[col].fillna(0).astype(np.int64)

        return pivoted

    def close(self) -> None:
        """TraceProcessor 세션을 정리합니다."""
        if self.tp is not None:
            try:
                self.tp.close()
            except Exception:
                pass
            self.tp = None
            logger.info("TraceProcessor session closed.")


def generate_mock_process_data() -> pd.DataFrame:
    """Mock 프로세스 레벨 PMU 데이터를 생성합니다.

    Returns:
        프로세스 레벨 PMU 카운터 DataFrame.
    """
    data = {
        "pid": [1000],
        "process_name": ["vendor.camera.provider@2.7-service"],
        "CPU_CYCLES": [2_500_000_000],
        "INST_RETIRED": [1_800_000_000],
        "STALL_FRONTEND": [250_000_000],
        "STALL_BACKEND": [900_000_000],
        "BR_MIS_PRED_RETIRED": [15_000_000],
    }
    return pd.DataFrame(data)


def generate_mock_thread_data(top_n: int = 20) -> pd.DataFrame:
    """Mock 스레드별 PMU 데이터를 생성합니다.

    Camera HAL의 대표적인 스레드 구성을 모사한 현실적인 테스트 데이터입니다.

    Args:
        top_n: 생성할 스레드 수.

    Returns:
        스레드별 PMU 카운터 DataFrame (CPU_CYCLES 내림차순).
    """
    np.random.seed(42)

    thread_profiles = [
        # (thread_name, tid, type, cpu_cycles_base, ipc_target, fe_pct, be_pct, br_miss_pct)
        ("ISP_Worker_0", 1001, "algorithm", 800_000_000, 0.5, 8, 55, 2),
        ("ISP_Worker_1", 1002, "algorithm", 720_000_000, 0.55, 7, 52, 1.8),
        ("3A_AlgoThread", 1003, "algorithm", 500_000_000, 0.6, 10, 48, 3.5),
        ("FD_Detection", 1004, "algorithm", 450_000_000, 0.45, 5, 62, 1.5),
        ("NR_Processing", 1005, "algorithm", 380_000_000, 0.4, 12, 58, 2.2),
        ("HDR_Merge", 1006, "algorithm", 320_000_000, 0.65, 6, 45, 4.0),
        ("JPEG_Encoder", 1007, "algorithm", 280_000_000, 0.7, 15, 35, 1.0),
        ("CamHAL_Main", 1008, "control", 200_000_000, 1.2, 18, 20, 8.5),
        ("RequestThread", 1009, "control", 180_000_000, 1.0, 22, 15, 12.0),
        ("ResultThread", 1010, "control", 150_000_000, 1.1, 20, 18, 9.0),
        ("CallbackProc", 1011, "control", 120_000_000, 0.95, 25, 22, 7.5),
        ("Metadata_Mgr", 1012, "control", 100_000_000, 0.8, 15, 30, 5.0),
        ("Buffer_Mgr", 1013, "control", 90_000_000, 0.85, 12, 35, 4.5),
        ("StreamConfig", 1014, "control", 70_000_000, 0.9, 10, 28, 6.0),
        ("EIS_Stabilize", 1015, "algorithm", 60_000_000, 0.55, 8, 50, 2.5),
        ("TNR_Thread", 1016, "algorithm", 50_000_000, 0.5, 9, 53, 2.0),
        ("SWRemosaic", 1017, "algorithm", 45_000_000, 0.42, 7, 60, 1.8),
        ("DumpThread", 1018, "control", 30_000_000, 1.5, 30, 10, 15.0),
        ("Sensor_Ctrl", 1019, "control", 25_000_000, 1.3, 20, 12, 11.0),
        ("Flash_Ctrl", 1020, "control", 20_000_000, 1.1, 22, 14, 10.0),
    ]

    records = []
    for i, (name, tid, ttype, cycles, ipc, fe, be, br) in enumerate(
        thread_profiles[:top_n]
    ):
        # 약간의 랜덤 변동 추가
        jitter = 1.0 + np.random.uniform(-0.05, 0.05)
        cpu_cycles = int(cycles * jitter)
        inst_retired = int(cpu_cycles * ipc * (1 + np.random.uniform(-0.02, 0.02)))
        stall_fe = int(cpu_cycles * fe / 100 * (1 + np.random.uniform(-0.03, 0.03)))
        stall_be = int(cpu_cycles * be / 100 * (1 + np.random.uniform(-0.03, 0.03)))
        br_miss = int(inst_retired * br / 100 * (1 + np.random.uniform(-0.05, 0.05)))

        records.append(
            {
                "tid": tid,
                "thread_name": name,
                "CPU_CYCLES": cpu_cycles,
                "INST_RETIRED": inst_retired,
                "STALL_FRONTEND": stall_fe,
                "STALL_BACKEND": stall_be,
                "BR_MIS_PRED_RETIRED": br_miss,
            }
        )

    df = pd.DataFrame(records)
    df = df.sort_values("CPU_CYCLES", ascending=False).reset_index(drop=True)
    return df
