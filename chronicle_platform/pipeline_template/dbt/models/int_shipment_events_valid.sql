-- Valid business events enriched with destination geography.
select
    s.*,
    p.district  as dest_district,
    p.statename as dest_state,
    p.latitude  as dest_lat,
    p.longitude as dest_lon
from {{ ref('stg_shipment_events') }} s
join {{ source('ref', 'pincodes') }} p
  on s.dest_pin = p.pincode
where s.status <> 'TEST'
  and regexp_full_match(s.dest_pin, '[1-9][0-9]{5}')
