-- Only synthetic fixtures. REFUND stores the authorized channel at the time of sale.
CREATE TABLE payment (
 order_id VARCHAR PRIMARY KEY, buyer VARCHAR NOT NULL, channel VARCHAR NOT NULL,
 paid_at TIMESTAMP NOT NULL, amount DECIMAL(19,2) NOT NULL, state VARCHAR NOT NULL,
 store_id VARCHAR NOT NULL
);
CREATE TABLE dim_store (
 store_id VARCHAR NOT NULL, store_name VARCHAR NOT NULL, region_code VARCHAR NOT NULL,
 region_name VARCHAR NOT NULL, valid_from TIMESTAMP NOT NULL, valid_until TIMESTAMP NOT NULL,
 PRIMARY KEY (store_id,valid_from), CHECK(valid_from<valid_until)
);
CREATE TABLE refund (
 refund_id VARCHAR PRIMARY KEY, order_id VARCHAR NOT NULL REFERENCES payment,
 channel VARCHAR NOT NULL, refunded_at TIMESTAMP NOT NULL,
 amount DECIMAL(19,2) NOT NULL, state VARCHAR NOT NULL
);
CREATE TABLE handles (
 id UUID PRIMARY KEY, actor VARCHAR NOT NULL, kind VARCHAR NOT NULL, trace UUID NOT NULL,
 payload VARCHAR NOT NULL, expires TIMESTAMP WITH TIME ZONE NOT NULL
);
CREATE INDEX handle_expiry ON handles(expires);
CREATE TABLE requests (
 actor VARCHAR NOT NULL, idem VARCHAR NOT NULL, plan UUID NOT NULL, result UUID NOT NULL,
 PRIMARY KEY(actor, idem)
);
CREATE TABLE actors (actor VARCHAR PRIMARY KEY);
CREATE TABLE audit_log (
 trace UUID NOT NULL, actor VARCHAR NOT NULL, phase VARCHAR NOT NULL, outcome VARCHAR NOT NULL,
 revision VARCHAR NOT NULL, metric VARCHAR, details VARCHAR,
 created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX by_actor_trace ON audit_log(actor, trace);

CREATE SCHEMA retail;
CREATE TABLE retail.fact_sales(
  paid_at TIMESTAMP NOT NULL, paid_amount DECIMAL(19,2) NOT NULL,
  channel VARCHAR NOT NULL, region_code VARCHAR NOT NULL
);
