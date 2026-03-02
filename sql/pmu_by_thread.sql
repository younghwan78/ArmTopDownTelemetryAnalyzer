-- ============================================================
-- 스레드별 PMU 카운터 추출 (상위 N개 스레드)
-- 리포트 Thread-Level Detail 섹션에 사용
-- ============================================================
-- 플레이스홀더:
--   {process_filters}  : config.yaml의 process_filter에서 동적 생성
--   {min_cpu_cycles}    : 노이즈 제거 임계값 (기본: 10000000)
--   {top_n}             : 분석할 상위 스레드 수 (기본: 20)
-- ============================================================
WITH thread_cycles AS (
    SELECT
        t.tid,
        t.name AS thread_name,
        pct.name AS counter_name,
        SUM(c.value) AS total_value
    FROM counter c
    JOIN perf_counter_track pct ON c.track_id = pct.id
    JOIN thread t ON pct.utid = t.id
    JOIN process p ON t.upid = p.id
    WHERE
        ({process_filters})
        AND pct.name IN (
            'cpu-cycles',
            'instructions',
            'stall-cycles-frontend',
            'stall-cycles-backend',
            'branch-misses'
        )
    GROUP BY t.tid, t.name, pct.name
),
ranked_threads AS (
    SELECT
        tid,
        SUM(CASE WHEN counter_name = 'cpu-cycles' THEN total_value ELSE 0 END) AS cycle_sum
    FROM thread_cycles
    GROUP BY tid
    HAVING cycle_sum >= {min_cpu_cycles}
    ORDER BY cycle_sum DESC
    LIMIT {top_n}
)
SELECT tc.*
FROM thread_cycles tc
JOIN ranked_threads rt ON tc.tid = rt.tid
