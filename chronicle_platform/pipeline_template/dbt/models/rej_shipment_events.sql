-- Events rejected because the destination PIN is malformed.
select *, 'malformed_dest_pin' as reject_reason
from {{ ref('stg_shipment_events') }}
where status <> 'TEST'
  and not regexp_full_match(dest_pin, '[1-9][0-9]{5}')
