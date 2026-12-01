SET LOCAL search_path TO enterprise, pg_catalog;

INSERT INTO regions VALUES
    (1, 'Northeast'), (2, 'Southeast'), (3, 'Midwest'),
    (4, 'Southwest'), (5, 'Mountain'), (6, 'Pacific');

INSERT INTO facilities
SELECT i, 1 + (i - 1) % 6, 'FAC-' || lpad(i::text, 3, '0'),
       region_name || CASE WHEN i <= 12 THEN ' Distribution ' ELSE ' Office ' END || i,
       CASE WHEN i <= 12 THEN 'warehouse' ELSE 'office' END
FROM generate_series(1, 24) AS g(i)
JOIN regions ON region_id = 1 + (i - 1) % 6;

INSERT INTO warehouses
SELECT i, i, 18000 + i * 2500 FROM generate_series(1, 12) AS g(i);

INSERT INTO departments VALUES
    (1, 'Operations'), (2, 'Sales'), (3, 'Finance'), (4, 'Procurement'),
    (5, 'Customer Support'), (6, 'Logistics'), (7, 'Analytics'), (8, 'Technology');

INSERT INTO employees
SELECT i, 1 + (i - 1) % 8, 1 + (i * 17 + i / 8) % 24,
       CASE WHEN i > 8 THEN 1 + (i - 1) % 8 END,
       'Employee ' || lpad(i::text, 3, '0'), date '2018-01-01' + ((i * 211) % 2200)
FROM generate_series(1, 240) AS g(i);

INSERT INTO customers
SELECT i, 'Customer ' || lpad(i::text, 6, '0'),
       CASE WHEN i % 13 < 3 THEN 'enterprise' WHEN i % 13 < 7 THEN 'small_business' ELSE 'retail' END,
       date '2019-01-01' + ((i * 97) % 1800)
FROM generate_series(1, 4000) AS g(i);

INSERT INTO customer_locations
SELECT c.customer_id * 10 + slot, c.customer_id, 1 + (c.customer_id * 17 + c.customer_id / 11 + slot) % 6,
       CASE slot WHEN 1 THEN 'primary' ELSE 'secondary' END
FROM customers AS c CROSS JOIN generate_series(1, 2) AS g(slot);

INSERT INTO product_categories VALUES
    (1, NULL, 'Computing'), (2, NULL, 'Office'), (3, NULL, 'Industrial'),
    (4, NULL, 'Safety'), (5, NULL, 'Facilities'), (6, NULL, 'Networking'),
    (7, 1, 'Laptops'), (8, 1, 'Monitors'), (9, 1, 'Keyboards'), (10, 1, 'Storage'),
    (11, 2, 'Furniture'), (12, 2, 'Paper'), (13, 2, 'Stationery'), (14, 2, 'Printing'),
    (15, 3, 'Power Tools'), (16, 3, 'Fasteners'), (17, 3, 'Measurement'), (18, 3, 'Machine Parts'),
    (19, 4, 'Eye Protection'), (20, 4, 'Workwear'), (21, 4, 'Hearing Protection'), (22, 4, 'First Aid'),
    (23, 5, 'Cleaning'), (24, 5, 'Lighting'), (25, 5, 'Air Filtration'), (26, 5, 'Packaging'),
    (27, 6, 'Switches'), (28, 6, 'Routers'), (29, 6, 'Cabling'), (30, 6, 'Wireless');

INSERT INTO products
SELECT i, category_id, 'SKU-' || lpad(i::text, 5, '0'),
       category_name || ' Series ' || (1 + (i - 1) / 24),
       (500 + (i * 1549 + i / 7) % 175000)::numeric / 100, i % 31 <> 0
FROM generate_series(1, 600) AS g(i)
JOIN product_categories ON category_id = 7 + (i - 1) % 24;

INSERT INTO suppliers
SELECT i, 1 + (i - 1) % 6, 'Supplier ' || lpad(i::text, 4, '0'),
       CASE WHEN i % 11 = 0 THEN 'strategic' WHEN i % 3 = 0 THEN 'preferred' ELSE 'standard' END
FROM generate_series(1, 120) AS g(i);

INSERT INTO supplier_products
SELECT 1 + (p.product_id * 7 + slot * 19 + p.product_id / 120) % 120, p.product_id,
       round(p.list_price * (0.42 + slot * 0.06 + (p.product_id % 9) * 0.02), 2),
       3 + (p.product_id * 11 + slot * 7) % 29
FROM products AS p CROSS JOIN generate_series(0, 2) AS g(slot);

INSERT INTO inventory_levels
SELECT w.warehouse_id, p.product_id, stock, least(stock, (p.product_id * 37 + w.warehouse_id) % 56),
       20 + (p.product_id * 11 + w.warehouse_id * 23) % 170
FROM warehouses AS w CROSS JOIN products AS p
CROSS JOIN LATERAL (SELECT (p.product_id * 19 + w.warehouse_id * 97) % 850 AS stock) AS v;

INSERT INTO inventory_movements
SELECT i, 1 + (i * 7 + i / 19) % 12, 1 + (i * 79 + i / 13) % 600,
       timestamp '2024-01-01' + (i * 151 % 17000) * interval '1 hour',
       (ARRAY['receipt', 'outbound', 'adjustment'])[1 + i % 3],
       (1 + (i * 37) % 93) * CASE i % 3 WHEN 1 THEN -1 WHEN 2 THEN CASE WHEN i % 2 = 0 THEN -1 ELSE 1 END ELSE 1 END
FROM generate_series(1, 48000) AS g(i);

INSERT INTO sales_channels VALUES
    (1, 'Online'), (2, 'Direct Sales'), (3, 'Marketplace'), (4, 'Partner');

INSERT INTO promotions
SELECT i, 'Promotion ' || to_char(month_start, 'YYYY-MM'), month_start,
       (month_start + interval '1 month - 1 day')::date, (5 + i % 6 * 3)::numeric / 100
FROM generate_series(1, 24) AS g(i)
CROSS JOIN LATERAL (SELECT (date '2024-01-01' + (i - 1) * interval '1 month')::date AS month_start) AS m;

INSERT INTO sales_orders
SELECT i, customer_id, customer_id * 10 + 1 + (i / 7) % 2, 1 + (i * 31 + i / 9) % 4,
       timestamp '2024-01-01' + ((i * 97 + i / 17) % 16800) * interval '1 hour',
       CASE WHEN i % 29 < 3 THEN 'open' WHEN i % 29 < 5 THEN 'cancelled'
            WHEN i % 29 < 8 THEN 'shipped' ELSE 'delivered' END
FROM generate_series(1, 24000) AS g(i)
CROSS JOIN LATERAL (SELECT 1 + (i * 1217 + i / 13) % 4000 AS customer_id) AS c;

INSERT INTO sales_order_items (order_id, line_number, product_id, promotion_id, quantity, unit_price, discount_amount)
SELECT o.order_id, ln.line_number, p.product_id, m.promotion_id, quantity, p.list_price,
       round(quantity * p.list_price * coalesce(m.discount_rate, 0), 2)
FROM sales_orders AS o
CROSS JOIN LATERAL generate_series(1, (2 + o.order_id % 4)::integer) AS ln(line_number)
JOIN products AS p ON p.product_id = 1 + (o.order_id * 137 + ln.line_number * 29 + o.order_id / 16) % 600
LEFT JOIN promotions AS m ON o.ordered_at::date BETWEEN m.starts_on AND m.ends_on
    AND (o.order_id + ln.line_number) % 5 = 0
CROSS JOIN LATERAL (SELECT 1 + ((o.order_id * 13 + ln.line_number * 3) % 8)::integer AS quantity) AS q;

INSERT INTO carriers VALUES
    (1, 'Northstar Freight'), (2, 'Summit Parcel'), (3, 'Blue River Logistics'), (4, 'Juniper Express'),
    (5, 'Compass Cargo'), (6, 'Silverline Courier'), (7, 'Atlas Linehaul'), (8, 'Cedar Transport');

INSERT INTO shipments
SELECT o.order_id * 10 + slot, o.order_id, 1 + (o.order_id * 31 + o.order_id / 17 + slot) % 12,
       1 + (o.order_id * 53 + o.order_id / 7 + slot) % 8, shipped_at,
       shipped_at + (2 + o.order_id % 4) * interval '1 day',
       CASE WHEN o.order_status = 'delivered' THEN shipped_at + (1 + (o.order_id * 7 + slot) % 8) * interval '1 day' END
FROM sales_orders AS o
CROSS JOIN LATERAL generate_series(1, CASE WHEN o.order_id % 7 = 0 THEN 2 ELSE 1 END) AS g(slot)
CROSS JOIN LATERAL (SELECT o.ordered_at + (slot * 16 + o.order_id % 22) * interval '1 hour' AS shipped_at) AS d
WHERE o.order_status IN ('shipped', 'delivered');

INSERT INTO shipment_items
SELECT s.shipment_id, i.order_id, i.line_number, i.quantity
FROM sales_order_items AS i
JOIN shipments AS s ON s.order_id = i.order_id
    AND s.shipment_id % 10 = CASE WHEN i.order_id % 7 = 0 THEN 1 + (i.line_number - 1) % 2 ELSE 1 END;

INSERT INTO shipment_events
SELECT shipment_id, 1, shipped_at, 'dispatched' FROM shipments
UNION ALL
SELECT shipment_id, 2, shipped_at + interval '12 hours', 'in_transit' FROM shipments
UNION ALL
SELECT shipment_id, 3, delivered_at, 'delivered' FROM shipments WHERE delivered_at IS NOT NULL;

INSERT INTO invoices (invoice_id, order_id, issued_on, due_on, net_amount, tax_amount)
SELECT o.order_id, o.order_id, issued_on, issued_on + 30,
       sum(i.net_amount), round(sum(i.net_amount) * 0.065, 2)
FROM sales_orders AS o
JOIN sales_order_items AS i USING (order_id)
JOIN (SELECT order_id, min(shipped_at)::date AS issued_on FROM shipments GROUP BY order_id) AS s USING (order_id)
GROUP BY o.order_id, issued_on;

INSERT INTO payments
SELECT invoice_id * 10 + slot, invoice_id, issued_on + (slot * 3 + (invoice_id % 19)::integer),
       (ARRAY['card', 'bank_transfer', 'account_credit'])[1 + (invoice_id + slot) % 3],
       CASE WHEN invoice_id % 11 = 0 THEN round(total_amount * 0.50, 2)
            WHEN invoice_id % 5 <> 0 THEN total_amount
            WHEN slot = 1 THEN round(total_amount * 0.60, 2)
            ELSE total_amount - round(total_amount * 0.60, 2) END
FROM invoices
CROSS JOIN LATERAL generate_series(1, CASE WHEN invoice_id % 5 = 0 AND invoice_id % 11 <> 0 THEN 2 ELSE 1 END) AS g(slot)
WHERE invoice_id % 7 <> 0;

INSERT INTO customer_returns
SELECT s.order_id, s.order_id, max(s.warehouse_id), max(s.delivered_at)::date + (1 + s.order_id % 15)::integer,
       CASE s.order_id % 4 WHEN 0 THEN 'requested' WHEN 1 THEN 'approved' ELSE 'refunded' END
FROM shipments AS s WHERE s.delivered_at IS NOT NULL AND s.order_id % 9 = 0
GROUP BY s.order_id;

INSERT INTO return_items
SELECT r.return_id, r.order_id, s.line_number, 1 + (r.return_id % s.shipped_quantity)::integer,
       (ARRAY['damaged', 'wrong_item', 'changed_mind'])[1 + (r.return_id / 9 + s.line_number) % 3],
       round(i.net_amount * (1 + r.return_id % s.shipped_quantity) / i.quantity, 2)
FROM customer_returns AS r
JOIN shipment_items AS s USING (order_id)
JOIN sales_order_items AS i USING (order_id, line_number)
WHERE s.line_number <= 1 + r.return_id % 2;

INSERT INTO refunds
SELECT r.return_id, r.return_id, r.requested_on + 3, sum(i.return_amount)
FROM customer_returns AS r JOIN return_items AS i USING (return_id)
WHERE r.return_status = 'refunded'
GROUP BY r.return_id, r.requested_on;

INSERT INTO purchase_orders
SELECT i, 1 + (i * 53 + i / 7) % 120, 1 + (i * 37 + i / 17) % 12, 4 + 8 * (i % 30),
       ordered_on, ordered_on + 5 + i % 23, CASE WHEN i % 11 = 0 THEN 'open' ELSE 'received' END
FROM generate_series(1, 5400) AS g(i)
CROSS JOIN LATERAL (SELECT date '2024-01-01' + (i * 67 + i / 11) % 690 AS ordered_on) AS d;

WITH catalog AS (
    SELECT supplier_id, array_agg(product_id ORDER BY product_id) AS product_ids
    FROM supplier_products GROUP BY supplier_id
)
INSERT INTO purchase_order_items
SELECT p.purchase_order_id, ln.line_number, p.supplier_id, s.product_id,
       15 + (p.purchase_order_id * 31 + s.product_id * 11 + ln.line_number) % 420, s.contract_unit_cost
FROM purchase_orders AS p JOIN catalog AS c USING (supplier_id)
CROSS JOIN LATERAL generate_series(1, (2 + p.purchase_order_id % 4)::integer) AS ln(line_number)
JOIN supplier_products AS s ON s.supplier_id = p.supplier_id
    AND s.product_id = c.product_ids[1 + (p.purchase_order_id * 7 + ln.line_number) % cardinality(c.product_ids)];

INSERT INTO goods_receipts
SELECT purchase_order_id, purchase_order_id, expected_on + ((purchase_order_id * 5 % 12) - 4)::integer
FROM purchase_orders WHERE purchase_status = 'received';

INSERT INTO goods_receipt_items
SELECT r.receipt_id, r.purchase_order_id, i.line_number,
       i.ordered_quantity - CASE WHEN (r.receipt_id + i.line_number) % 17 = 0 THEN 3 ELSE 0 END
FROM goods_receipts AS r JOIN purchase_order_items AS i USING (purchase_order_id);

INSERT INTO service_levels VALUES
    (1, 'Standard', 72), (2, 'Priority', 36), (3, 'Critical', 12);

INSERT INTO support_tickets
SELECT o.order_id, o.customer_id, CASE WHEN o.order_id % 5 <> 0 THEN o.order_id END,
       5 + 8 * (o.order_id % 30), 1 + (o.order_id / 17) % 3,
       (ARRAY['delivery', 'billing', 'product', 'returns', 'account'])[1 + (o.order_id / 11) % 5],
       opened_at,
       CASE WHEN o.order_id % 17 <> 0 THEN opened_at + (2 + (o.order_id / 7) % 110) * interval '1 hour' END
FROM sales_orders AS o
CROSS JOIN LATERAL (SELECT o.ordered_at + (24 + o.order_id % 141) * interval '1 hour' AS opened_at) AS d
WHERE o.order_id % 4 = 0 OR o.order_id % 13 = 0;

INSERT INTO support_ticket_events
SELECT ticket_id, 1, opened_at, 'opened' FROM support_tickets
UNION ALL
SELECT ticket_id, 2, opened_at + interval '1 hour', 'assigned' FROM support_tickets
UNION ALL
SELECT ticket_id, 3, resolved_at, 'resolved' FROM support_tickets WHERE resolved_at IS NOT NULL;
