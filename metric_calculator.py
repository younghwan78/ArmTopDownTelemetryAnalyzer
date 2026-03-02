"""
metric_calculator.py - 메트릭 연산 모듈

Perfetto에서 추출한 PMU 카운터 DataFrame에 ARM Top-Down
Microarchitecture Level 1 기반의 파생 메트릭을 계산하여 추가합니다.

메트릭:
  - IPC (Instructions Per Cycle)
  - Frontend Bound %
  - Backend Bound %
  - Bad Speculation Rate %
"""

import logging
import re
from typing import List

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# 스레드 유형 분류 패턴
_ALGORITHM_PATTERNS: List[re.Pattern] = [
    re.compile(r"(?i)(worker|algo|isp|fd|nr|hdr|jpeg|eis|tnr|remosaic|process|detect|merge|encode)"),
]

_CONTROL_PATTERNS: List[re.Pattern] = [
    re.compile(r"(?i)(main|ctrl|callback|request|result|config|mgr|manager|dump|sensor|flash|monitor)"),
]


def calculate_metrics(df: pd.DataFrame) -> pd.DataFrame:
    """DataFrame에 Top-Down Level 1 파생 메트릭 컬럼을 추가합니다.

    입력 DataFrame에는 다음 컬럼이 있어야 합니다:
      - CPU_CYCLES
      - INST_RETIRED
      - STALL_FRONTEND
      - STALL_BACKEND
      - BR_MIS_PRED_RETIRED

    추가되는 컬럼:
      - ipc: INST_RETIRED / CPU_CYCLES
      - frontend_bound_pct: (STALL_FRONTEND / CPU_CYCLES) * 100
      - backend_bound_pct: (STALL_BACKEND / CPU_CYCLES) * 100
      - bad_speculation_rate_pct: (BR_MIS_PRED_RETIRED / INST_RETIRED) * 100

    Args:
        df: PMU 카운터가 포함된 DataFrame.

    Returns:
        파생 메트릭이 추가된 DataFrame (원본 수정하지 않음).

    Raises:
        ValueError: 필수 PMU 컬럼이 누락된 경우.
    """
    required = ["CPU_CYCLES", "INST_RETIRED", "STALL_FRONTEND", "STALL_BACKEND", "BR_MIS_PRED_RETIRED"]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required PMU columns: {missing}")

    result = df.copy()

    cycles = result["CPU_CYCLES"].astype(np.float64)
    instructions = result["INST_RETIRED"].astype(np.float64)
    stall_fe = result["STALL_FRONTEND"].astype(np.float64)
    stall_be = result["STALL_BACKEND"].astype(np.float64)
    br_miss = result["BR_MIS_PRED_RETIRED"].astype(np.float64)

    # IPC: Instructions Per Cycle (분모 0 방지)
    result["ipc"] = np.where(cycles > 0, instructions / cycles, 0.0)
    result["ipc"] = result["ipc"].round(2)

    # Frontend Bound %
    result["frontend_bound_pct"] = np.where(
        cycles > 0, (stall_fe / cycles) * 100.0, 0.0
    )
    result["frontend_bound_pct"] = result["frontend_bound_pct"].round(2)

    # Backend Bound %
    result["backend_bound_pct"] = np.where(
        cycles > 0, (stall_be / cycles) * 100.0, 0.0
    )
    result["backend_bound_pct"] = result["backend_bound_pct"].round(2)

    # Bad Speculation Rate %
    result["bad_speculation_rate_pct"] = np.where(
        instructions > 0, (br_miss / instructions) * 100.0, 0.0
    )
    result["bad_speculation_rate_pct"] = result["bad_speculation_rate_pct"].round(2)

    logger.info("Calculated metrics for %d rows", len(result))
    return result


def classify_thread(thread_name: str) -> str:
    """스레드 이름 패턴으로 성격을 분류합니다.

    Args:
        thread_name: 스레드 이름.

    Returns:
        "algorithm", "control", 또는 "unknown".
    """
    if not thread_name:
        return "unknown"

    for pattern in _ALGORITHM_PATTERNS:
        if pattern.search(thread_name):
            return "algorithm"

    for pattern in _CONTROL_PATTERNS:
        if pattern.search(thread_name):
            return "control"

    return "unknown"


def add_thread_classification(df: pd.DataFrame) -> pd.DataFrame:
    """DataFrame에 스레드 분류 컬럼을 추가합니다.

    Args:
        df: thread_name 컬럼이 있는 DataFrame.

    Returns:
        thread_type 컬럼이 추가된 DataFrame.
    """
    if "thread_name" not in df.columns:
        logger.warning("No 'thread_name' column found, skipping classification")
        return df

    result = df.copy()
    result["thread_type"] = result["thread_name"].apply(classify_thread)

    type_counts = result["thread_type"].value_counts().to_dict()
    logger.info("Thread classification: %s", type_counts)

    return result


def calculate_process_metrics(process_df: pd.DataFrame) -> pd.DataFrame:
    """프로세스 레벨 DataFrame에도 동일한 메트릭을 계산합니다.

    Args:
        process_df: 프로세스별 PMU 카운터 DataFrame.

    Returns:
        파생 메트릭이 추가된 DataFrame.
    """
    return calculate_metrics(process_df)
