{{ config(materialized='incremental', incremental_strategy='delete+insert', unique_key='batch_date') }}
-- Daily partition of shipment status events, partitioned by the IST calendar date.
select
    event_id,
    shipment_id,
    status,
    event_ts,
    cast(event_ts + interval 330 minute as date) as event_date_ist,
    origin_pin,
    dest_pin,
    dest_district,
    dest_state,
    region,
    weight_kg,
    payment_mode,
    batch_date,
    run_id
from {{ ref('int_shipment_events_valid') }}
where batch_date = cast('{{ var("batch_date") }}' as date)
  and cast(event_ts + interval 330 minute as date) = cast('{{ var("batch_date") }}' as date)
