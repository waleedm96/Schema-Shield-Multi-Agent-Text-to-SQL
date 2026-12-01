WITH shipped AS (
    SELECT p.category_id, sum(i.shipped_quantity) AS shipped_units
    FROM shipment_items AS i
    JOIN shipments AS s ON s.shipment_id = i.shipment_id
    JOIN sales_order_items AS l ON l.order_id = i.order_id AND l.line_number = i.line_number
    JOIN products AS p ON p.product_id = l.product_id
    WHERE s.delivered_at >= TIMESTAMP '2025-01-01' AND s.delivered_at < TIMESTAMP '2026-01-01'
    GROUP BY p.category_id
), returned AS (
    SELECT p.category_id, sum(i.returned_quantity) AS refunded_units, sum(i.return_amount) AS refund_value
    FROM return_items AS i
    JOIN refunds AS f ON f.return_id = i.return_id
    JOIN sales_order_items AS l ON l.order_id = i.order_id AND l.line_number = i.line_number
    JOIN products AS p ON p.product_id = l.product_id
    JOIN shipment_items AS si ON si.order_id = l.order_id AND si.line_number = l.line_number
    JOIN shipments AS s ON s.shipment_id = si.shipment_id
    WHERE s.delivered_at >= TIMESTAMP '2025-01-01' AND s.delivered_at < TIMESTAMP '2026-01-01'
    GROUP BY p.category_id
)
SELECT c.category_name, s.shipped_units, coalesce(r.refunded_units, 0) AS refunded_units,
       round(100.0 * coalesce(r.refunded_units, 0) / s.shipped_units, 2) AS refunded_pct,
       coalesce(r.refund_value, 0) AS refund_value
FROM shipped AS s
JOIN product_categories AS c ON c.category_id = s.category_id
LEFT JOIN returned AS r ON r.category_id = s.category_id
ORDER BY refunded_pct DESC, c.category_name
LIMIT 10;
