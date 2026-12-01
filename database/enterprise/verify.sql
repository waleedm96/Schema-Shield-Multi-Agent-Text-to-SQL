WITH order_values AS (
    SELECT order_id, sum(net_amount) AS net_amount FROM sales_order_items GROUP BY order_id
), paid_values AS (
    SELECT invoice_id, sum(payment_amount) AS amount FROM payments GROUP BY invoice_id
), return_values AS (
    SELECT return_id, sum(return_amount) AS amount FROM return_items GROUP BY return_id
)
SELECT 'invoice_line_amounts' AS check_name, count(*) AS violations
FROM invoices AS i JOIN order_values AS v USING (order_id)
WHERE i.net_amount <> v.net_amount
UNION ALL
SELECT 'payments_above_invoice_total', count(*)
FROM invoices AS i JOIN paid_values AS p USING (invoice_id)
WHERE p.amount > i.total_amount
UNION ALL
SELECT 'shipments_before_order', count(*)
FROM shipments AS s JOIN sales_orders AS o USING (order_id)
WHERE s.shipped_at < o.ordered_at
UNION ALL
SELECT 'shipments_for_unfulfilled_orders', count(*)
FROM shipments AS s JOIN sales_orders AS o USING (order_id)
WHERE o.order_status NOT IN ('shipped', 'delivered')
UNION ALL
SELECT 'shipment_line_quantities', count(*)
FROM sales_order_items AS i
JOIN sales_orders AS o USING (order_id)
LEFT JOIN shipment_items AS s USING (order_id, line_number)
WHERE o.order_status IN ('shipped', 'delivered') AND s.shipped_quantity IS DISTINCT FROM i.quantity
UNION ALL
SELECT 'returns_above_shipped_quantity', count(*)
FROM return_items AS r JOIN shipment_items AS s USING (order_id, line_number)
WHERE r.returned_quantity > s.shipped_quantity
UNION ALL
SELECT 'refund_amounts', count(*)
FROM refunds AS f JOIN return_values AS r USING (return_id)
WHERE f.refund_amount <> r.amount
UNION ALL
SELECT 'receipts_above_ordered_quantity', count(*)
FROM goods_receipt_items AS r JOIN purchase_order_items AS p USING (purchase_order_id, line_number)
WHERE r.received_quantity > p.ordered_quantity
UNION ALL
SELECT 'receipt_timestamps', count(*)
FROM goods_receipts AS r JOIN purchase_orders AS p USING (purchase_order_id)
WHERE r.received_on < p.ordered_on OR p.purchase_status <> 'received'
UNION ALL
SELECT 'ticket_history', count(*)
FROM support_tickets AS t
LEFT JOIN support_ticket_events AS e ON e.ticket_id = t.ticket_id AND e.event_type = 'resolved'
WHERE t.resolved_at IS DISTINCT FROM e.event_at;
