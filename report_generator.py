"""
report_generator.py - HTML 리포트 렌더링 모듈

Jinja2를 사용하여 Process Summary → Thread Detail → AI Insights
계층 구조의 HTML 리포트를 생성합니다.
"""

import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

import pandas as pd
from jinja2 import Environment, FileSystemLoader

logger = logging.getLogger(__name__)


def _format_number(n: int) -> str:
    """숫자를 천 단위 구분 포맷으로 변환합니다.

    Args:
        n: 정수 값.

    Returns:
        천 단위 구분된 문자열, 예: "1,234,567,890"
    """
    return f"{n:,}"


def _prepare_process_summary(process_df: pd.DataFrame) -> Dict[str, Any]:
    """프로세스 레벨 요약 데이터를 생성합니다.

    Args:
        process_df: 프로세스 레벨 메트릭 DataFrame (1행).

    Returns:
        프로세스 요약 딕셔너리.
    """
    if process_df.empty:
        return {
            "process_name": "N/A",
            "cpu_cycles_fmt": "0",
            "inst_retired_fmt": "0",
            "ipc": 0.0,
            "frontend_bound_pct": 0.0,
            "backend_bound_pct": 0.0,
            "bad_speculation_rate_pct": 0.0,
        }

    row = process_df.iloc[0]
    return {
        "process_name": row.get("process_name", "Unknown Process"),
        "cpu_cycles_fmt": _format_number(int(row.get("CPU_CYCLES", 0))),
        "inst_retired_fmt": _format_number(int(row.get("INST_RETIRED", 0))),
        "ipc": row.get("ipc", 0.0),
        "frontend_bound_pct": row.get("frontend_bound_pct", 0.0),
        "backend_bound_pct": row.get("backend_bound_pct", 0.0),
        "bad_speculation_rate_pct": row.get("bad_speculation_rate_pct", 0.0),
    }


def _prepare_table_data(thread_df: pd.DataFrame) -> List[Dict[str, Any]]:
    """스레드 DataFrame을 템플릿 호환 리스트로 변환합니다.

    Args:
        thread_df: 스레드 레벨 메트릭 DataFrame.

    Returns:
        스레드 데이터 딕셔너리 리스트.
    """
    records = []
    for _, row in thread_df.iterrows():
        records.append(
            {
                "tid": int(row.get("tid", 0)),
                "thread_name": row.get("thread_name", "unknown"),
                "thread_type": row.get("thread_type", "unknown"),
                "cpu_cycles_fmt": _format_number(int(row.get("CPU_CYCLES", 0))),
                "inst_retired_fmt": _format_number(int(row.get("INST_RETIRED", 0))),
                "ipc": row.get("ipc", 0.0),
                "frontend_bound_pct": row.get("frontend_bound_pct", 0.0),
                "backend_bound_pct": row.get("backend_bound_pct", 0.0),
                "bad_speculation_rate_pct": row.get("bad_speculation_rate_pct", 0.0),
            }
        )
    return records


def generate_report(
    process_df: pd.DataFrame,
    thread_df: pd.DataFrame,
    insights_html: str,
    scenario_name: str,
    output_path: str,
    template_dir: Optional[str] = None,
) -> str:
    """Jinja2 HTML 리포트를 렌더링하고 파일로 저장합니다.

    Args:
        process_df: 프로세스 레벨 메트릭 DataFrame.
        thread_df: 스레드 레벨 메트릭 DataFrame (thread_type 포함).
        insights_html: LLM 분석 인사이트 HTML 문자열.
        scenario_name: 시나리오 이름.
        output_path: 출력 HTML 파일 경로.
        template_dir: Jinja2 템플릿 디렉터리 경로.

    Returns:
        생성된 HTML 파일의 절대 경로.
    """
    if template_dir is None:
        template_dir = os.path.join(os.path.dirname(__file__), "templates")

    env = Environment(
        loader=FileSystemLoader(template_dir),
        autoescape=False,
    )
    template = env.get_template("template.html")

    # 템플릿 데이터 구성
    context = {
        "scenario_name": scenario_name,
        "analysis_timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "process_summary": _prepare_process_summary(process_df),
        "thread_data": _prepare_table_data(thread_df),
        "thread_count": len(thread_df),
        "insights_html": insights_html,
    }

    html = template.render(**context)

    # 출력 디렉터리 생성
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    abs_path = os.path.abspath(output_path)
    logger.info("Report generated: %s", abs_path)
    return abs_path
