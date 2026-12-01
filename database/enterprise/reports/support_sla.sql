WITH resolved AS (
    SELECT t.service_level_id, c.customer_segment, t.ticket_topic,
           extract(epoch FROM t.resolved_at - t.opened_at) / 3600 AS resolution_hours
    FROM support_tickets AS t
    JOIN customers AS c ON c.customer_id = t.customer_id
    WHERE t.resolved_at >= TIMESTAMP '2025-01-01' AND t.resolved_at < TIMESTAMP '2026-01-01'
)
SELECT r.customer_segment, r.ticket_topic, l.service_level_name, count(*) AS resolved_count,
       round(avg(r.resolution_hours), 2) AS avg_hours,
       sum(CASE WHEN r.resolution_hours > l.target_hours THEN 1 ELSE 0 END) AS sla_breaches
FROM resolved AS r
JOIN service_levels AS l ON l.service_level_id = r.service_level_id
GROUP BY r.customer_segment, r.ticket_topic, l.service_level_name
HAVING count(*) >= 10
ORDER BY sla_breaches DESC, r.customer_segment, r.ticket_topic, l.service_level_name
LIMIT 10;
