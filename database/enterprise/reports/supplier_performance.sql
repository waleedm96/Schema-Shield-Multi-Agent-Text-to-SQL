WITH quantities AS (
    SELECT r.purchase_order_id, sum(i.ordered_quantity) AS ordered_units,
           sum(ri.received_quantity) AS received_units
    FROM goods_receipts AS r
    JOIN goods_receipt_items AS ri
      ON ri.receipt_id = r.receipt_id AND ri.purchase_order_id = r.purchase_order_id
    JOIN purchase_order_items AS i
      ON i.purchase_order_id = ri.purchase_order_id AND i.line_number = ri.line_number
    GROUP BY r.purchase_order_id
)
SELECT s.supplier_name, count(*) AS received_orders,
       sum(CASE WHEN r.received_on > p.expected_on THEN 1 ELSE 0 END) AS late_orders,
       round(100.0 * sum(q.received_units) / sum(q.ordered_units), 2) AS unit_fill_pct
FROM purchase_orders AS p
JOIN suppliers AS s ON s.supplier_id = p.supplier_id
JOIN goods_receipts AS r ON r.purchase_order_id = p.purchase_order_id
JOIN quantities AS q ON q.purchase_order_id = p.purchase_order_id
WHERE r.received_on >= DATE '2025-01-01' AND r.received_on < DATE '2026-01-01'
GROUP BY s.supplier_name
HAVING count(*) >= 10
ORDER BY late_orders DESC, received_orders DESC, s.supplier_name
LIMIT 10;
