# Enterprise PostgreSQL dataset

This synthetic wholesale distribution dataset covers the order-to-cash and procure-to-pay processes across six regions and twelve warehouses. The schema stays within one namespace so SchemaShield can discover foreign keys across functional areas.

| Connection | Value |
| --- | --- |
| Server | `127.0.0.1:55432` |
| Database | `schemashield_enterprise` |
| Schema | `enterprise` |
| Query login | `schemashield_reader` |
| Data directory | `.runtime/enterprise/cluster` |

For a desktop SQL client, use the reader entry in `.runtime/enterprise/credentials.json` as the password. The generated credentials and cluster files are local and ignored by version control.

## Start and query

Run these commands from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe scripts\enterprise_db.py setup
.\.venv\Scripts\python.exe scripts\enterprise_db.py status
.\.venv\Scripts\python.exe scripts\enterprise_db.py ask "How many sales orders are there?"
```

`setup` installs the dataset once and leaves PostgreSQL running. `ask` accepts the configured inference endpoint or starts the local Qwen model for the session. Omit the question for an interactive session. The PostgreSQL server remains available after the model session ends.

```powershell
.\.venv\Scripts\python.exe scripts\enterprise_db.py stop
.\.venv\Scripts\python.exe scripts\enterprise_db.py start
```

## Schema and volume

Open [Schema Explorer](http://127.0.0.1:8050/schema) while the dashboard is running to browse each table's description, columns, key constraints, and sample records.

| Area | Representative tables |
| --- | --- |
| Organization | `regions`, `facilities`, `warehouses`, `departments`, `employees` |
| Customers and catalog | `customers`, `customer_locations`, `products`, `product_categories`, `promotions` |
| Sales and fulfillment | `sales_channels`, `sales_orders`, `sales_order_items`, `carriers`, `shipments`, `shipment_items`, `shipment_events` |
| Finance and returns | `invoices`, `payments`, `customer_returns`, `return_items`, `refunds` |
| Supply and inventory | `suppliers`, `supplier_products`, `purchase_orders`, `purchase_order_items`, `goods_receipts`, `goods_receipt_items`, `inventory_levels`, `inventory_movements` |
| Support | `service_levels`, `support_tickets`, `support_ticket_events` |

The 456,819 rows include 24,000 orders, 84,000 sales lines, 22,699 shipments, 20,119 payments, and 7,385 support tickets. The data includes split shipments, partial payments, unpaid invoices, partial receipts, refunds, and SLA breaches. The [DDL](../database/enterprise/001_schema.sql) defines composite foreign keys, generated amounts, check constraints, and employee and category hierarchies. The [seed](../database/enterprise/002_seed.sql) generates repeatable data and the [indexes](../database/enterprise/003_indexes.sql) support common joins and reporting filters.

```mermaid
erDiagram
    CUSTOMERS ||--o{ SALES_ORDERS : places
    SALES_ORDERS ||--|{ SALES_ORDER_ITEMS : contains
    PRODUCTS ||--o{ SALES_ORDER_ITEMS : sold_on
    SALES_ORDERS ||--o{ SHIPMENTS : fulfilled_by
    WAREHOUSES ||--o{ SHIPMENTS : dispatches
    SHIPMENTS ||--|{ SHIPMENT_ITEMS : contains
    SALES_ORDER_ITEMS ||--o| SHIPMENT_ITEMS : fulfilled_as
    SALES_ORDERS ||--o| INVOICES : billed_by
    INVOICES ||--o{ PAYMENTS : settled_by
    SALES_ORDERS ||--o{ CUSTOMER_RETURNS : has
    CUSTOMER_RETURNS ||--o| REFUNDS : refunded_by
    SUPPLIERS ||--o{ PURCHASE_ORDERS : receives
    PURCHASE_ORDERS ||--|{ PURCHASE_ORDER_ITEMS : contains
    PRODUCTS ||--o{ PURCHASE_ORDER_ITEMS : ordered_on
    PURCHASE_ORDERS ||--o| GOODS_RECEIPTS : fulfilled_by
    CUSTOMERS ||--o{ SUPPORT_TICKETS : opens
    SALES_ORDERS o|--o{ SUPPORT_TICKETS : referenced_by
```

## Multi-table reports

Run reference SQL through the same read-only adapter used by generated queries.

```powershell
.\.venv\Scripts\python.exe scripts\enterprise_db.py verify
.\.venv\Scripts\python.exe scripts\enterprise_db.py report regional_revenue
```

| Report | Question |
| --- | --- |
| [regional_revenue](../database/enterprise/reports/regional_revenue.sql) | Which two parent product categories accounted for the most delivered net sales in each shipping region in 2025? |
| [receivables](../database/enterprise/reports/receivables.sql) | How much invoiced revenue was overdue at the start of 2026, by customer segment? |
| [supplier_performance](../database/enterprise/reports/supplier_performance.sql) | Which ten suppliers had the most late receipts in 2025, and what were their unit fill rates? |
| [returns_by_category](../database/enterprise/reports/returns_by_category.sql) | Which categories had the highest refunded unit rates for shipments delivered in 2025? |
| [support_sla](../database/enterprise/reports/support_sla.sql) | Where did the most resolved tickets exceed SLA targets in 2025, by segment, topic, and service level? |

`verify` checks financial reconciliation, fulfillment quantities, chronology, and reader privileges, then executes all five reports. These reports provide reference answers for evaluating the natural-language model on this dataset.
