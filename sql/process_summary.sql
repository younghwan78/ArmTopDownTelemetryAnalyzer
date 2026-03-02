-- ============================================================
-- 타겟 프로세스의 전체 PMU 카운터 합산
-- 리포트 상단 Process-Level Summary 섹션에 사용
-- ============================================================
-- 플레이스홀더:
--   {process_filters} : config.yaml의 process_filter에서 동적 생성
--                        예: LOWER(p.name) LIKE '%camera%' OR LOWER(p.name) LIKE '%hal%'
-- ============================================================
SELECT
    p.pid,
    p.name AS process_name,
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
GROUP BY p.pid, p.name, pct.name
