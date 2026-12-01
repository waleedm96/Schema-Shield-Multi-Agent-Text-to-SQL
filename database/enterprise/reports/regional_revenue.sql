WITH revenue AS (
    SELECT r.region_name, parent.category_name AS category, sum(i.net_amount) AS net_sales
    FROM sales_orders AS o
    JOIN customer_locations AS a
      ON a.customer_id = o.customer_id AND a.location_id = o.shipping_location_id
    JOIN regions AS r ON r.region_id = a.region_id
    JOIN sales_order_items AS i ON i.order_id = o.order_id
    JOIN products AS p ON p.product_id = i.product_id
    JOIN product_categories AS leaf ON leaf.category_id = p.category_id
    JOIN product_categories AS parent ON parent.category_id = leaf.parent_category_id
    WHERE o.order_status = 'delivered'
      AND o.ordered_at >= TIMESTAMP '2025-01-01'
      AND o.ordered_at < TIMESTAMP '2026-01-01'
    GROUP BY r.region_name, parent.category_name
), ranked AS (
    SELECT region_name, category, net_sales,
           row_number() OVER (PARTITION BY region_name ORDER BY net_sales DESC, category) AS region_rank
    FROM revenue
)
SELECT region_name, category, net_sales, region_rank
FROM ranked
WHERE region_rank <= 2
ORDER BY region_name, region_rank;
