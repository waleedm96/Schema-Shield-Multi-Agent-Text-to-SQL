CREATE SCHEMA enterprise;
SET LOCAL search_path TO enterprise, pg_catalog;

CREATE TABLE regions (
    region_id integer PRIMARY KEY,
    region_name text UNIQUE NOT NULL
);

CREATE TABLE facilities (
    facility_id integer PRIMARY KEY,
    region_id integer NOT NULL REFERENCES regions,
    facility_code text UNIQUE NOT NULL,
    facility_name text NOT NULL,
    facility_type text NOT NULL CHECK (facility_type IN ('warehouse', 'office'))
);

CREATE TABLE warehouses (
    warehouse_id integer PRIMARY KEY,
    facility_id integer UNIQUE NOT NULL REFERENCES facilities,
    capacity_units integer NOT NULL CHECK (capacity_units > 0)
);

CREATE TABLE departments (
    department_id integer PRIMARY KEY,
    department_name text UNIQUE NOT NULL
);

CREATE TABLE employees (
    employee_id integer PRIMARY KEY,
    department_id integer NOT NULL REFERENCES departments,
    facility_id integer NOT NULL REFERENCES facilities,
    manager_id integer REFERENCES employees,
    employee_name text NOT NULL,
    hired_on date NOT NULL,
    CHECK (manager_id IS NULL OR manager_id <> employee_id)
);

CREATE TABLE customers (
    customer_id integer PRIMARY KEY,
    customer_name text NOT NULL,
    customer_segment text NOT NULL CHECK (customer_segment IN ('retail', 'small_business', 'enterprise')),
    joined_on date NOT NULL
);

CREATE TABLE customer_locations (
    location_id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers,
    region_id integer NOT NULL REFERENCES regions,
    location_kind text NOT NULL CHECK (location_kind IN ('primary', 'secondary')),
    UNIQUE (customer_id, location_id),
    UNIQUE (customer_id, location_kind)
);

CREATE TABLE product_categories (
    category_id integer PRIMARY KEY,
    parent_category_id integer REFERENCES product_categories,
    category_name text UNIQUE NOT NULL,
    CHECK (parent_category_id IS NULL OR parent_category_id <> category_id)
);

CREATE TABLE products (
    product_id integer PRIMARY KEY,
    category_id integer NOT NULL REFERENCES product_categories,
    sku text UNIQUE NOT NULL,
    product_name text NOT NULL,
    list_price numeric(12,2) NOT NULL CHECK (list_price > 0),
    active boolean NOT NULL
);

CREATE TABLE suppliers (
    supplier_id integer PRIMARY KEY,
    region_id integer NOT NULL REFERENCES regions,
    supplier_name text UNIQUE NOT NULL,
    supplier_tier text NOT NULL CHECK (supplier_tier IN ('strategic', 'preferred', 'standard'))
);

CREATE TABLE supplier_products (
    supplier_id integer NOT NULL REFERENCES suppliers,
    product_id integer NOT NULL REFERENCES products,
    contract_unit_cost numeric(12,2) NOT NULL CHECK (contract_unit_cost > 0),
    contracted_lead_days integer NOT NULL CHECK (contracted_lead_days > 0),
    PRIMARY KEY (supplier_id, product_id)
);

CREATE TABLE inventory_levels (
    warehouse_id integer NOT NULL REFERENCES warehouses,
    product_id integer NOT NULL REFERENCES products,
    units_on_hand integer NOT NULL CHECK (units_on_hand >= 0),
    units_reserved integer NOT NULL CHECK (units_reserved BETWEEN 0 AND units_on_hand),
    reorder_point integer NOT NULL CHECK (reorder_point >= 0),
    PRIMARY KEY (warehouse_id, product_id)
);

CREATE TABLE inventory_movements (
    movement_id bigint PRIMARY KEY,
    warehouse_id integer NOT NULL,
    product_id integer NOT NULL,
    movement_at timestamp NOT NULL,
    movement_type text NOT NULL CHECK (movement_type IN ('receipt', 'outbound', 'adjustment')),
    quantity_delta integer NOT NULL CHECK (quantity_delta <> 0),
    FOREIGN KEY (warehouse_id, product_id) REFERENCES inventory_levels,
    CHECK (movement_type = 'adjustment' OR (movement_type = 'receipt') = (quantity_delta > 0))
);

CREATE TABLE sales_channels (
    channel_id integer PRIMARY KEY,
    channel_name text UNIQUE NOT NULL
);

CREATE TABLE promotions (
    promotion_id integer PRIMARY KEY,
    promotion_name text UNIQUE NOT NULL,
    starts_on date NOT NULL,
    ends_on date NOT NULL CHECK (ends_on >= starts_on),
    discount_rate numeric(5,4) NOT NULL CHECK (discount_rate BETWEEN 0 AND 1)
);

CREATE TABLE sales_orders (
    order_id bigint PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers,
    shipping_location_id integer NOT NULL,
    channel_id integer NOT NULL REFERENCES sales_channels,
    ordered_at timestamp NOT NULL,
    order_status text NOT NULL CHECK (order_status IN ('open', 'cancelled', 'shipped', 'delivered')),
    FOREIGN KEY (customer_id, shipping_location_id) REFERENCES customer_locations (customer_id, location_id),
    UNIQUE (customer_id, order_id)
);

CREATE TABLE sales_order_items (
    order_id bigint NOT NULL REFERENCES sales_orders,
    line_number integer NOT NULL CHECK (line_number > 0),
    product_id integer NOT NULL REFERENCES products,
    promotion_id integer REFERENCES promotions,
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(12,2) NOT NULL CHECK (unit_price > 0),
    discount_amount numeric(12,2) NOT NULL CHECK (discount_amount BETWEEN 0 AND quantity * unit_price),
    net_amount numeric(14,2) GENERATED ALWAYS AS (quantity * unit_price - discount_amount) STORED,
    PRIMARY KEY (order_id, line_number)
);

CREATE TABLE carriers (
    carrier_id integer PRIMARY KEY,
    carrier_name text UNIQUE NOT NULL
);

CREATE TABLE shipments (
    shipment_id bigint PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES sales_orders,
    warehouse_id integer NOT NULL REFERENCES warehouses,
    carrier_id integer NOT NULL REFERENCES carriers,
    shipped_at timestamp NOT NULL,
    promised_at timestamp NOT NULL,
    delivered_at timestamp CHECK (delivered_at >= shipped_at),
    UNIQUE (order_id, shipment_id),
    CHECK (promised_at >= shipped_at)
);

CREATE TABLE shipment_items (
    shipment_id bigint NOT NULL,
    order_id bigint NOT NULL,
    line_number integer NOT NULL,
    shipped_quantity integer NOT NULL CHECK (shipped_quantity > 0),
    PRIMARY KEY (shipment_id, line_number),
    UNIQUE (order_id, line_number),
    FOREIGN KEY (order_id, shipment_id) REFERENCES shipments (order_id, shipment_id),
    FOREIGN KEY (order_id, line_number) REFERENCES sales_order_items
);

CREATE TABLE shipment_events (
    shipment_id bigint NOT NULL REFERENCES shipments,
    event_number integer NOT NULL CHECK (event_number > 0),
    event_at timestamp NOT NULL,
    event_type text NOT NULL CHECK (event_type IN ('dispatched', 'in_transit', 'delivered')),
    PRIMARY KEY (shipment_id, event_number)
);

CREATE TABLE invoices (
    invoice_id bigint PRIMARY KEY,
    order_id bigint UNIQUE NOT NULL REFERENCES sales_orders,
    issued_on date NOT NULL,
    due_on date NOT NULL CHECK (due_on >= issued_on),
    net_amount numeric(14,2) NOT NULL CHECK (net_amount > 0),
    tax_amount numeric(14,2) NOT NULL CHECK (tax_amount >= 0),
    total_amount numeric(14,2) GENERATED ALWAYS AS (net_amount + tax_amount) STORED
);

CREATE TABLE payments (
    payment_id bigint PRIMARY KEY,
    invoice_id bigint NOT NULL REFERENCES invoices,
    paid_at timestamp NOT NULL,
    payment_method text NOT NULL CHECK (payment_method IN ('card', 'bank_transfer', 'account_credit')),
    payment_amount numeric(14,2) NOT NULL CHECK (payment_amount > 0)
);

CREATE TABLE customer_returns (
    return_id bigint PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES sales_orders,
    warehouse_id integer NOT NULL REFERENCES warehouses,
    requested_on date NOT NULL,
    return_status text NOT NULL CHECK (return_status IN ('requested', 'approved', 'refunded')),
    UNIQUE (order_id, return_id)
);

CREATE TABLE return_items (
    return_id bigint NOT NULL,
    order_id bigint NOT NULL,
    line_number integer NOT NULL,
    returned_quantity integer NOT NULL CHECK (returned_quantity > 0),
    return_reason text NOT NULL CHECK (return_reason IN ('damaged', 'wrong_item', 'changed_mind')),
    return_amount numeric(14,2) NOT NULL CHECK (return_amount > 0),
    PRIMARY KEY (return_id, line_number),
    FOREIGN KEY (order_id, return_id) REFERENCES customer_returns (order_id, return_id),
    FOREIGN KEY (order_id, line_number) REFERENCES sales_order_items
);

CREATE TABLE refunds (
    refund_id bigint PRIMARY KEY,
    return_id bigint UNIQUE NOT NULL REFERENCES customer_returns,
    refunded_on date NOT NULL,
    refund_amount numeric(14,2) NOT NULL CHECK (refund_amount > 0)
);

CREATE TABLE purchase_orders (
    purchase_order_id bigint PRIMARY KEY,
    supplier_id integer NOT NULL REFERENCES suppliers,
    warehouse_id integer NOT NULL REFERENCES warehouses,
    buyer_employee_id integer NOT NULL REFERENCES employees,
    ordered_on date NOT NULL,
    expected_on date NOT NULL CHECK (expected_on >= ordered_on),
    purchase_status text NOT NULL CHECK (purchase_status IN ('open', 'received')),
    UNIQUE (purchase_order_id, supplier_id)
);

CREATE TABLE purchase_order_items (
    purchase_order_id bigint NOT NULL,
    line_number integer NOT NULL CHECK (line_number > 0),
    supplier_id integer NOT NULL,
    product_id integer NOT NULL,
    ordered_quantity integer NOT NULL CHECK (ordered_quantity > 0),
    unit_cost numeric(12,2) NOT NULL CHECK (unit_cost > 0),
    PRIMARY KEY (purchase_order_id, line_number),
    FOREIGN KEY (purchase_order_id, supplier_id) REFERENCES purchase_orders (purchase_order_id, supplier_id),
    FOREIGN KEY (supplier_id, product_id) REFERENCES supplier_products
);

CREATE TABLE goods_receipts (
    receipt_id bigint PRIMARY KEY,
    purchase_order_id bigint UNIQUE NOT NULL REFERENCES purchase_orders,
    received_on date NOT NULL,
    UNIQUE (purchase_order_id, receipt_id)
);

CREATE TABLE goods_receipt_items (
    receipt_id bigint NOT NULL,
    purchase_order_id bigint NOT NULL,
    line_number integer NOT NULL,
    received_quantity integer NOT NULL CHECK (received_quantity > 0),
    PRIMARY KEY (receipt_id, line_number),
    FOREIGN KEY (purchase_order_id, receipt_id) REFERENCES goods_receipts (purchase_order_id, receipt_id),
    FOREIGN KEY (purchase_order_id, line_number) REFERENCES purchase_order_items
);

CREATE TABLE service_levels (
    service_level_id integer PRIMARY KEY,
    service_level_name text UNIQUE NOT NULL,
    target_hours integer NOT NULL CHECK (target_hours > 0)
);

CREATE TABLE support_tickets (
    ticket_id bigint PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers,
    order_id bigint,
    assigned_employee_id integer NOT NULL REFERENCES employees,
    service_level_id integer NOT NULL REFERENCES service_levels,
    ticket_topic text NOT NULL,
    opened_at timestamp NOT NULL,
    resolved_at timestamp CHECK (resolved_at >= opened_at),
    FOREIGN KEY (customer_id, order_id) REFERENCES sales_orders (customer_id, order_id)
);

CREATE TABLE support_ticket_events (
    ticket_id bigint NOT NULL REFERENCES support_tickets,
    event_number integer NOT NULL CHECK (event_number > 0),
    event_at timestamp NOT NULL,
    event_type text NOT NULL CHECK (event_type IN ('opened', 'assigned', 'resolved')),
    PRIMARY KEY (ticket_id, event_number)
);
