-- Typed, one row per ingested event.
select
    event_id,
    shipment_id,
    upper(status)                                   as status,
    strptime(event_ts, '%Y-%m-%dT%H:%M:%SZ')        as event_ts,
    origin_pin,
    dest_pin,
    region,
    weight_kg,
    payment_mode,
    shipper_gstin,
    consignee_mobile,
    consignee_kyc,
    batch_date,
    run_id
from {{ source('raw', 'ingested_events') }}
