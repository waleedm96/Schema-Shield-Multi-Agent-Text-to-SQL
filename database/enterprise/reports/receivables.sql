WITH settled AS (
    SELECT invoice_id, sum(payment_amount) AS amount_paid
    FROM payments
    WHERE paid_at < TIMESTAMP '2026-01-01'
    GROUP BY invoice_id
), overdue AS (
    SELECT o.customer_id, i.total_amount - coalesce(s.amount_paid, 0) AS open_balance
    FROM invoices AS i
    JOIN sales_orders AS o ON o.order_id = i.order_id
    LEFT JOIN settled AS s ON s.invoice_id = i.invoice_id
    WHERE i.due_on < DATE '2026-01-01' AND i.total_amount > coalesce(s.amount_paid, 0)
)
SELECT c.customer_segment, count(*) AS overdue_invoices, round(sum(o.open_balance), 2) AS open_balance
FROM overdue AS o
JOIN customers AS c ON c.customer_id = o.customer_id
GROUP BY c.customer_segment
ORDER BY open_balance DESC;
