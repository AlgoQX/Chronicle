-- raw.ingested_events -> main.stg_shipment_events on 2026-12-20: 10000 in, 5029 out, filtered 0, rejected 0, missing 4971, duplicated 0, extra 0
-- expected: missing = 0, duplicated = 0, extra = 0
with up as (select event_id, count(*) as n from raw.ingested_events where batch_date = DATE '2026-12-20' group by 1),
dn as (select event_id, count(*) as n from main.stg_shipment_events where batch_date = DATE '2026-12-20' group by 1)
select
  (select count(*) from raw.ingested_events where batch_date = DATE '2026-12-20')            as upstream_rows,
  (select count(*) from main.stg_shipment_events where batch_date = DATE '2026-12-20')          as downstream_rows,
  0                                                                  as declared_filtered,
  0                                                                   as declared_rejected,
  (select count(*) from up left join dn using (event_id) where dn.event_id is null) as missing,
  (select count(*) from up join dn using (event_id) where dn.n > up.n)    as duplicated,
  (select coalesce(sum(dn.n - up.n), 0) from up join dn using (event_id) where dn.n > up.n) as excess_rows,
  (select count(*) from up join dn using (event_id) where dn.n < up.n)    as partial,
  (select count(*) from dn left join up using (event_id) where up.event_id is null) as extra;
