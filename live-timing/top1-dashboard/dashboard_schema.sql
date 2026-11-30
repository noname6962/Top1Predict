-- Apply after top1-collector/supabase/schema.sql in a test project first.
-- Called only by trusted Streamlit server after OIDC iss/sub authorization.
begin;
alter table public.commands drop constraint if exists commands_type_check;
alter table public.commands add constraint commands_type_check check (type in ('START', 'STOP', 'CORRECT_SESSION'));
-- Streamlit's trusted backend reads these rows directly with its service-role key.
grant select on public.collector_summaries, public.collector_status, public.commands to service_role;
create table if not exists public.dashboard_recording_state (
    installation_id text primary key references public.installation_owners(installation_id),
    event_id uuid not null,
    start_command_id uuid not null references public.commands(id),
    stop_command_id uuid references public.commands(id)
);
create table if not exists public.dashboard_command_audit (
    command_id uuid primary key references public.commands(id),
    issuer text not null,
    subject text not null,
    created_at timestamptz not null default now()
);
alter table public.dashboard_recording_state enable row level security;
alter table public.dashboard_command_audit enable row level security;
revoke all on public.dashboard_recording_state, public.dashboard_command_audit from public, anon, authenticated;

create or replace function public.dashboard_submit_command(
    p_command_id uuid, p_installation_id text, p_event_id uuid, p_type text,
    p_payload jsonb, p_actor_issuer text, p_actor_subject text
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    existing public.commands%rowtype;
    active public.dashboard_recording_state%rowtype;
    start_command public.commands%rowtype;
    stop_command public.commands%rowtype;
begin
    if p_command_id is null or p_event_id is null or p_type not in ('START', 'STOP')
       or coalesce(trim(p_actor_issuer), '') = '' or coalesce(trim(p_actor_subject), '') = ''
       or jsonb_typeof(p_payload) is distinct from 'object' then
        raise exception 'Nieprawidłowe polecenie' using errcode = '22023';
    end if;
    perform 1 from public.installation_owners where installation_id = p_installation_id for update;
    if not found then raise exception 'Nieznana instalacja' using errcode = 'P0002'; end if;
    select * into existing from public.commands where id = p_command_id;
    if found then
        if existing.installation_id <> p_installation_id or existing.event_id <> p_event_id
           or existing.type <> p_type or existing.payload is distinct from p_payload
           or not exists (select 1 from public.dashboard_command_audit
                          where command_id = p_command_id and issuer = p_actor_issuer and subject = p_actor_subject) then
            raise exception 'Konflikt identyfikatora polecenia' using errcode = '23505';
        end if;
        return to_jsonb(existing);
    end if;
    select * into active from public.dashboard_recording_state where installation_id = p_installation_id;
    if found then
        select * into start_command from public.commands where id = active.start_command_id;
        if active.stop_command_id is not null then
            select * into stop_command from public.commands where id = active.stop_command_id;
        end if;
        if start_command.status in ('expired', 'failed', 'rejected')
           or (stop_command.id is not null and stop_command.status = 'applied') then
            delete from public.dashboard_recording_state where installation_id = p_installation_id;
            active := null;
        end if;
    end if;
    if p_type = 'START' and active.installation_id is not null then
        raise exception 'Istnieją aktywne zawody lub polecenie startu' using errcode = '23505';
    end if;
    if p_type = 'STOP' and (active.installation_id is null or active.event_id <> p_event_id) then
        raise exception 'Brak aktywnych zawodów o tym identyfikatorze' using errcode = '23505';
    end if;
    if p_type = 'STOP' and active.stop_command_id is not null then
        select * into stop_command from public.commands where id = active.stop_command_id;
        if stop_command.status = 'pending' then
            return to_jsonb(stop_command);
        end if;
    end if;
    insert into public.commands(id, installation_id, event_id, type, payload, expires_at)
    values (p_command_id, p_installation_id, p_event_id, p_type, p_payload, now() + interval '5 minutes')
    returning * into existing;
    insert into public.dashboard_command_audit(command_id, issuer, subject)
    values (p_command_id, p_actor_issuer, p_actor_subject);
    if p_type = 'START' then
        insert into public.dashboard_recording_state(installation_id, event_id, start_command_id)
        values (p_installation_id, p_event_id, p_command_id);
    else
        update public.dashboard_recording_state set stop_command_id = p_command_id
        where installation_id = p_installation_id;
    end if;
    return to_jsonb(existing);
end;
$$;
revoke all on function public.dashboard_submit_command(uuid,text,uuid,text,jsonb,text,text) from public, anon, authenticated;
grant execute on function public.dashboard_submit_command(uuid,text,uuid,text,jsonb,text,text) to service_role;

create or replace function public.dashboard_submit_correction(
    p_command_id uuid, p_installation_id text, p_event_id uuid, p_session_id uuid,
    p_configuration text, p_direction text, p_run_type text, p_reason text,
    p_actor_issuer text, p_actor_subject text
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    existing public.commands%rowtype;
    correction jsonb;
begin
    if p_command_id is null or p_event_id is null or p_session_id is null
       or p_configuration is null or p_configuration not in ('indoor', 'outdoor', 'unknown')
       or p_direction is null or p_direction not in ('normal', 'reverse', 'unknown')
       or p_run_type is null or p_run_type not in ('race', 'training', 'qualifying', 'unknown')
       or coalesce(trim(p_reason), '') = '' or coalesce(trim(p_actor_issuer), '') = ''
       or coalesce(trim(p_actor_subject), '') = '' then
        raise exception 'Nieprawidłowa korekta sesji' using errcode = '22023';
    end if;
    perform 1 from public.installation_owners where installation_id = p_installation_id for update;
    if not found then raise exception 'Nieznana instalacja' using errcode = 'P0002'; end if;
    correction := jsonb_build_object('session_id', p_session_id::text, 'configuration', p_configuration,
        'direction', p_direction, 'run_type', p_run_type, 'reason', trim(p_reason),
        'actor_issuer', p_actor_issuer, 'actor_subject', p_actor_subject);
    select * into existing from public.commands where id = p_command_id;
    if found then
        if existing.installation_id <> p_installation_id or existing.event_id <> p_event_id
           or existing.type <> 'CORRECT_SESSION' or existing.payload is distinct from correction
           or not exists (select 1 from public.dashboard_command_audit
                          where command_id = p_command_id and issuer = p_actor_issuer and subject = p_actor_subject) then
            raise exception 'Konflikt identyfikatora polecenia' using errcode = '23505';
        end if;
        return to_jsonb(existing);
    end if;
    if not exists (select 1 from public.collector_summaries
                   where installation_id = p_installation_id and kind = 'session'
                     and object_id = p_session_id::text and payload->>'event_id' = p_event_id::text) then
        raise exception 'Sesja nie należy do podanych zawodów lub instalacji' using errcode = 'P0002';
    end if;
    insert into public.commands(id, installation_id, event_id, type, payload, expires_at)
    values (p_command_id, p_installation_id, p_event_id, 'CORRECT_SESSION', correction, now() + interval '5 minutes')
    returning * into existing;
    insert into public.dashboard_command_audit(command_id, issuer, subject)
    values (p_command_id, p_actor_issuer, p_actor_subject);
    return to_jsonb(existing);
end;
$$;
revoke all on function public.dashboard_submit_correction(uuid,text,uuid,uuid,text,text,text,text,text,text) from public, anon, authenticated;
grant execute on function public.dashboard_submit_correction(uuid,text,uuid,uuid,text,text,text,text,text,text) to service_role;
commit;
