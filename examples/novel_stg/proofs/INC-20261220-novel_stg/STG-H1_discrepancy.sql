-- raw.ingested_events -> main.stg_shipment_events on 2026-12-20: 10000 in, 5029 out, filtered 0, rejected 0, missing 4971, duplicated 0, partial 0, extra 0; unaccountable identity rows: upstream NULL 0, blank 0; downstream NULL 0, blank 0; rejection NULL 0, blank 0, rogue IDs 0, over-count IDs 0, partial-count IDs 0 (ambiguous rejection attribution)
-- expected: missing = 0, duplicated = 0, extra = 0
with up as (select event_id, count(*) as n from raw.ingested_events as chronicle_upstream where batch_date = DATE '2026-12-20' and nullif(trim(cast(event_id as varchar)), '') is not null group by 1),
dn as (select event_id, count(*) as n from main.stg_shipment_events where batch_date = DATE '2026-12-20' and nullif(trim(cast(event_id as varchar)), '') is not null group by 1)
select
  (select count(*) from raw.ingested_events where batch_date = DATE '2026-12-20')            as upstream_rows,
  (select count(*) from main.stg_shipment_events where batch_date = DATE '2026-12-20')          as downstream_rows,
  (select count(*) from raw.ingested_events where batch_date = DATE '2026-12-20' and event_id is null) as upstream_null_ids,
  (select count(*) from raw.ingested_events where batch_date = DATE '2026-12-20' and event_id is not null and trim(cast(event_id as varchar)) = '') as upstream_blank_ids,
  (select count(*) from main.stg_shipment_events where batch_date = DATE '2026-12-20' and event_id is null) as downstream_null_ids,
  (select count(*) from main.stg_shipment_events where batch_date = DATE '2026-12-20' and event_id is not null and trim(cast(event_id as varchar)) = '') as downstream_blank_ids,
  0                                                                  as declared_filtered,
  0                                                                   as declared_rejected,
  0                                                        as rejection_null_ids,
  0                                                       as rejection_blank_ids,
  0                                                       as rejection_rogue_ids,
  0                                                        as rejection_over_ids,
  0                                                     as rejection_partial_ids,
  (select count(*) from up left join dn using (event_id) where dn.event_id is null) as missing,
  (select count(*) from up join dn using (event_id) where dn.n > up.n)    as duplicated,
  (select coalesce(sum(dn.n - up.n), 0) from up join dn using (event_id) where dn.n > up.n) as excess_rows,
  (select count(*) from up join dn using (event_id) where dn.n < up.n)    as partial,
  (select count(*) from dn left join up using (event_id) where up.event_id is null) as extra;
