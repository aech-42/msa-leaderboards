-- Route 666: lets the Discord bot take back a time it added (the 🗑️ reaction).
-- Run this ONCE in Supabase: SQL Editor > New query > paste > Run.
-- 1) Change the phrase on the line marked CHANGE ME to a long random one. Keep it secret.
-- 2) Put the same phrase in GitHub as a secret called DELETE_SECRET.

create table if not exists bot_secrets (key text primary key, value text not null);
alter table bot_secrets enable row level security;   -- no policies: the public key can't read it

insert into bot_secrets (key, value)
values ('delete_phrase', 'CHANGE ME to a long random phrase')                  -- <<< CHANGE ME
on conflict (key) do update set value = excluded.value;

create or replace function delete_added_time(
  p_secret text, p_name text, p_track integer, p_vehicle integer, p_cs integer,
  p_kind text, p_online text, p_perks text
) returns integer
language plpgsql security definer set search_path = public as $$
declare n integer;
begin
  if p_secret is distinct from (select value from bot_secrets where key = 'delete_phrase') then
    raise exception 'not allowed';
  end if;
  delete from added_times where ctid = (
    select ctid from added_times
    where name = p_name and track = p_track and vehicle = p_vehicle and cs = p_cs and kind = p_kind
      and coalesce(online, '') = coalesce(p_online, '') and coalesce(perks, '') = coalesce(p_perks, '')
    limit 1);
  get diagnostics n = row_count;
  return n;
end $$;

revoke all on function delete_added_time(text, text, integer, integer, integer, text, text, text) from public;
grant execute on function delete_added_time(text, text, integer, integer, integer, text, text, text) to anon, authenticated;

-- Also lets hardcore times through if you haven't run this line before:
alter table added_times drop constraint if exists added_times_kind_check;
