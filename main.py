"""
main.py - Camera HAL 성능 진단 파이프라인 CLI 진입점

Perfetto 트레이스에서 ARM PMU 카운터를 추출하고,
Top-Down Level 1 메트릭을 계산한 후,
LLM 인사이트가 포함된 HTML 리포트를 생성합니다.

Usage:
    python main.py --trace <trace.pftrace> [--scenario <name>] [--output <path>]
    python main.py --mock [--scenario <name>] [--top-n 15]
"""

import argparse
import logging
import os
import sys
from pathlib import Path

from trace_parser import load_config, TraceParser, generate_mock_process_data, generate_mock_thread_data
from metric_calculator import calculate_metrics, add_thread_classification, calculate_process_metrics
from llm_analyzer import analyze
from report_generator import generate_report


def setup_logging(verbose: bool = False) -> None:
    """로깅 설정.

    Args:
        verbose: True이면 DEBUG 레벨, False이면 INFO 레벨.
    """
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)-7s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def parse_args() -> argparse.Namespace:
    """CLI 인자를 파싱합니다.

    Returns:
        파싱된 인자 네임스페이스.
    """
    parser = argparse.ArgumentParser(
        description="Camera HAL Performance Analyzer — ARM Top-Down Level 1",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Mock 데이터로 실행:
  python main.py --mock --scenario "Mock_CameraHAL"

  # 실제 트레이스 분석:
  python main.py --trace capture.pftrace --scenario "4K_Recording"

  # 상위 10개 스레드만 분석:
  python main.py --mock --top-n 10
        """,
    )

    parser.add_argument(
        "--trace",
        type=str,
        default=None,
        help=".pftrace 파일 경로 (--mock 시 불필요)",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="config.yaml 경로 (기본: ./config.yaml)",
    )
    parser.add_argument(
        "--scenario",
        type=str,
        default=None,
        help="시나리오 이름 (기본: 트레이스 파일명에서 추출)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="출력 HTML 파일 경로 (기본: output/report.html)",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=None,
        help="분석할 상위 스레드 수 (config.yaml보다 우선)",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Mock 데이터로 파이프라인 실행 (트레이스 파일 불필요)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="상세 로깅 출력",
    )

    return parser.parse_args()


def main() -> int:
    """메인 파이프라인을 실행합니다.

    Returns:
        종료 코드 (0: 성공, 1: 실패).
    """
    args = parse_args()
    setup_logging(args.verbose)

    logger = logging.getLogger("main")
    logger.info("=" * 60)
    logger.info("Camera HAL Performance Analyzer")
    logger.info("=" * 60)

    # ── Step 1: Config 로드 ──
    config = load_config(args.config)
    logger.info("Configuration loaded.")

    # CLI 인자로 config override
    if args.top_n is not None:
        config["analysis"]["top_n_threads"] = args.top_n

    top_n = config["analysis"]["top_n_threads"]

    # ── Step 2: 데이터 추출 ──
    if args.mock:
        logger.info("🧪 Mock mode: generating synthetic data...")
        process_df = generate_mock_process_data()
        thread_df = generate_mock_thread_data(top_n=top_n)
        scenario_name = args.scenario or "Mock_CameraHAL_Test"
    else:
        if not args.trace:
            logger.error("Error: --trace 또는 --mock 옵션이 필요합니다.")
            return 1

        scenario_name = args.scenario or Path(args.trace).stem
        logger.info("📂 Loading trace: %s", args.trace)

        parser = TraceParser(config)
        try:
            parser.load(args.trace)
            process_df = parser.extract_process_summary()
            thread_df = parser.extract_thread_pmu(top_n=top_n)
        except FileNotFoundError as e:
            logger.error("❌ %s", e)
            return 1
        except RuntimeError as e:
            logger.error("❌ %s", e)
            return 1
        finally:
            parser.close()

    logger.info(
        "📊 Data extracted: process=%d rows, threads=%d rows",
        len(process_df),
        len(thread_df),
    )

    if thread_df.empty:
        logger.warning("⚠️ No thread data found. Report will be empty.")

    # ── Step 3: 메트릭 계산 ──
    logger.info("📐 Calculating metrics...")
    process_df = calculate_process_metrics(process_df)
    thread_df = calculate_metrics(thread_df)
    thread_df = add_thread_classification(thread_df)

    logger.info(
        "✅ Metrics calculated. Thread types: %s",
        thread_df["thread_type"].value_counts().to_dict() if "thread_type" in thread_df.columns else "N/A",
    )

    # ── Step 4: LLM 인사이트 생성 ──
    logger.info("🤖 Generating LLM insights...")
    llm_config = config.get("llm", {})
    insights_html = analyze(thread_df, config=llm_config)
    logger.info("✅ Insights generated (%d chars)", len(insights_html))

    # ── Step 5: HTML 리포트 생성 ──
    output_path = args.output or os.path.join("output", "report.html")
    logger.info("📝 Generating HTML report...")
    report_path = generate_report(
        process_df=process_df,
        thread_df=thread_df,
        insights_html=insights_html,
        scenario_name=scenario_name,
        output_path=output_path,
    )

    logger.info("=" * 60)
    logger.info("✅ Report generated successfully!")
    logger.info("📄 Output: %s", report_path)
    logger.info("=" * 60)

    return 0


if __name__ == "__main__":
    sys.exit(main())
