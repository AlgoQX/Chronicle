{{ config(materialized='incremental', incremental_strategy='delete+insert', unique_key='batch_date') }}
-- Daily cash-on-delivery collections: one row per COD status event, partitioned by the IST calendar date.
select
    event_id,
    shipment_id,
    status,
    event_ts,
    cast(event_ts + interval 330 minute as date) as event_date_ist,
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
  and payment_mode = 'COD'
  and cast(event_ts + interval 330 minute as date) = cast('{{ var("batch_date") }}' as date)
