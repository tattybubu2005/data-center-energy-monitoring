-- Проверки для демонстрационных данных ноября 2026 года.
-- Каждый запрос можно выполнить отдельно в базе results/monitor.sqlite.
-- Временные метки хранятся в UTC. Все операции предназначены для чтения.

-- 1. Итоги по принятым интервалам. Мощность задана в кВт, шаг равен 0,25 ч.
SELECT count(*) AS intervals,
       round(sum(total) * 0.25, 2) AS dc_kwh,
       round(sum(it) * 0.25, 2) AS it_kwh,
       round(sum(cooling) * 0.25, 2) AS cooling_kwh,
       round(sum(other) * 0.25, 2) AS other_kwh,
       round(sum(total) / sum(it), 4) AS pue,
       max(total) AS peak_kw,
       sum(CASE WHEN total/it > 1.65 THEN 1 ELSE 0 END) AS signals
FROM samples
WHERE ts >= '2026-11-01' AND ts < '2026-12-01';

-- 2. Четверти часа без измерений, включая возможный пропуск целых суток.
WITH RECURSIVE grid(utc) AS (
    SELECT '2026-11-01 00:00:00'
    UNION ALL
    SELECT datetime(utc, '+15 minutes')
    FROM grid WHERE utc < '2026-11-30 23:45:00'
)
SELECT g.utc AS gap_start, datetime(g.utc, '+15 minutes') AS gap_end
FROM grid AS g
LEFT JOIN samples AS s
    ON s.ts = strftime('%Y-%m-%dT%H:%M:%S+00:00', g.utc)
WHERE s.ts IS NULL
ORDER BY g.utc;

-- 3. Сопоставимые интервалы 1 и 2 ноября. Запрос из приложения № 1.
SELECT count(*) AS matched,
       sum(a.total)*0.25 AS day_1_kwh,
       sum(b.total)*0.25 AS day_2_kwh,
       sum(b.total-a.total)*0.25 AS delta_kwh
FROM samples a JOIN samples b
  ON substr(a.ts,12,5) = substr(b.ts,12,5)
WHERE substr(a.ts,1,10) = '2026-11-01'
  AND substr(b.ts,1,10) = '2026-11-02';

-- 4. Сигналы. Максимум отношения и максимум мощности приходятся на разные интервалы.
SELECT ts, total AS dc_kw, it AS it_kw, round(total / it, 4) AS ratio
FROM samples
WHERE ts >= '2026-11-01' AND ts < '2026-12-01' AND total / it > 1.65
ORDER BY ts;

-- 5. Чувствительность числа сигналов к выбранному порогу.
WITH limits(threshold) AS (VALUES (1.65), (1.75), (1.77), (2.00))
SELECT threshold, sum(CASE WHEN total / it > threshold THEN 1 ELSE 0 END) AS signals
FROM limits CROSS JOIN samples
WHERE ts >= '2026-11-01' AND ts < '2026-12-01'
GROUP BY threshold ORDER BY threshold;

-- 6. Рост за сутки и вклад искусственной добавки к мощности охлаждения.
WITH energy AS (
    SELECT substr(ts, 1, 10) AS day, sum(total)*0.25 AS kwh
    FROM samples
    WHERE ts >= '2026-11-14' AND ts < '2026-11-16'
    GROUP BY substr(ts, 1, 10) HAVING count(*) = 96
)
SELECT round(b.kwh-a.kwh, 2) AS increase_kwh,
       round(100*(b.kwh-a.kwh)/a.kwh, 2) AS increase_pct,
       40.0*2 AS added_cooling_kwh,
       round(b.kwh-40.0*2-a.kwh, 2) AS background_change_kwh
FROM energy AS a CROSS JOIN energy AS b
WHERE a.day='2026-11-14' AND b.day='2026-11-15';
