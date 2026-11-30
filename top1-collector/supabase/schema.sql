-- Migracja do zastosowania w nowym projekcie Supabase przez właściciela bazy.
-- Nie tworzy kont ani nie przyznaje uprawnień do wysyłania poleceń z panelu.
-- Konto administracyjne powinno utworzyć mapowanie installation_owners oraz
-- polecenia z zaufanego, odrębnie autoryzowanego kanału administracyjnego.
begin;

create table if not exists public.installation_owners (
    installation_id text primary key check (length(trim(installation_id)) > 0),
    owner_uid uuid not null unique references auth.users(id) on delete restrict
);

create table if not exists public.commands (
    id uuid primary key,
    installation_id text not null references public.installation_owners(installation_id),
    event_id uuid not null,
    type text not null check (type in ('START', 'STOP')),
    payload jsonb not null default '{}'::jsonb check (jsonb_typeof(payload) = 'object'),
    status text not null default 'pending'
        check (status in ('pending', 'applied', 'expired', 'failed', 'rejected')),
    created_at timestamptz not null default now(),
    expires_at timestamptz not null,
    acknowledged_at timestamptz,
    acknowledgement_details jsonb,
    check (expires_at > created_at)
);
create index if not exists commands_pending_installation_idx
    on public.commands (installation_id, created_at, id) where status = 'pending';

create table if not exists public.collector_status (
    installation_id text primary key references public.installation_owners(installation_id),
    revision bigint not null check (revision > 0),
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    updated_at timestamptz not null default now()
);

create table if not exists public.collector_messages (
    installation_id text not null references public.installation_owners(installation_id),
    message_id text not null check (length(trim(message_id)) > 0),
    kind text not null,
    object_id text not null,
    revision bigint not null check (revision > 0),
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    accepted boolean,
    created_at timestamptz not null default now(),
    primary key (installation_id, message_id)
);

create table if not exists public.collector_summaries (
    installation_id text not null references public.installation_owners(installation_id),
    kind text not null,
    object_id text not null,
    revision bigint not null check (revision > 0),
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    updated_at timestamptz not null default now(),
    primary key (installation_id, kind, object_id)
);

alter table public.installation_owners enable row level security;
alter table public.commands enable row level security;
alter table public.collector_status enable row level security;
alter table public.collector_messages enable row level security;
alter table public.collector_summaries enable row level security;

revoke all on public.installation_owners, public.commands, public.collector_status,
    public.collector_messages, public.collector_summaries from public, anon, authenticated;

-- Mapowanie można odczytać wyłącznie dla własnej uwierzytelnionej tożsamości.
grant select on public.installation_owners to authenticated;
drop policy if exists owner_read_self on public.installation_owners;
create policy owner_read_self on public.installation_owners for select to authenticated
    using (owner_uid = (select auth.uid()));

grant select on public.commands to authenticated;
drop policy if exists collector_read_commands on public.commands;
create policy collector_read_commands on public.commands for select to authenticated
    using (exists (
        select 1 from public.installation_owners o
        where o.installation_id = commands.installation_id and o.owner_uid = (select auth.uid())
    ));

-- Założenie: funkcje SECURITY DEFINER tworzy uprzywilejowany właściciel tabel,
-- a rola authenticated nie ma bezpośredniego zapisu tabel. Każda funkcja
-- sprawdza auth.uid() i własność instalacji wewnątrz tej samej transakcji.
create or replace function public.collector_acknowledge(
    p_installation_id text, p_command_id uuid, p_status text, p_details jsonb
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    current_command public.commands%rowtype;
begin
    if auth.uid() is null or not exists (
        select 1 from public.installation_owners
        where installation_id = p_installation_id and owner_uid = auth.uid()
    ) then
        raise exception 'Brak dostępu do instalacji' using errcode = '42501';
    end if;
    if p_status is null or p_status not in ('applied', 'expired', 'failed', 'rejected') then
        raise exception 'Nieprawidłowy status potwierdzenia' using errcode = '22023';
    end if;
    select * into current_command from public.commands
        where id = p_command_id and installation_id = p_installation_id for update;
    if not found then
        raise exception 'Nie znaleziono polecenia' using errcode = 'P0002';
    end if;
    if current_command.status = p_status then
        if current_command.acknowledgement_details is distinct from p_details then
            raise exception 'Sprzeczne szczegóły potwierdzenia' using errcode = '23505';
        end if;
        return jsonb_build_object('status', p_status, 'duplicate', true);
    end if;
    if current_command.status <> 'pending' then
        raise exception 'Nie można zmienić końcowego statusu' using errcode = '23505';
    end if;
    update public.commands set status = p_status, acknowledged_at = now(),
        acknowledgement_details = p_details where id = p_command_id;
    return jsonb_build_object('status', p_status, 'duplicate', false);
end;
$$;

create or replace function public.collector_publish_status(
    p_installation_id text, p_payload jsonb
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    incoming_revision bigint;
    existing public.collector_status%rowtype;
begin
    if auth.uid() is null or not exists (
        select 1 from public.installation_owners
        where installation_id = p_installation_id and owner_uid = auth.uid()
    ) then
        raise exception 'Brak dostępu do instalacji' using errcode = '42501';
    end if;
    if jsonb_typeof(p_payload) is distinct from 'object'
       or coalesce(p_payload->>'revision', '') !~ '^[1-9][0-9]*$' then
        raise exception 'Wymagana dodatnia całkowita revision' using errcode = '22023';
    end if;
    incoming_revision := (p_payload->>'revision')::bigint;
    insert into public.collector_status (installation_id, revision, payload)
    values (p_installation_id, incoming_revision, p_payload)
    on conflict (installation_id) do update set
        revision = excluded.revision, payload = excluded.payload, updated_at = now()
        where public.collector_status.revision < excluded.revision;
    if found then
        return jsonb_build_object('accepted', true, 'duplicate', false);
    end if;
    select * into existing from public.collector_status
        where installation_id = p_installation_id for update;
    if existing.revision = incoming_revision and existing.payload is distinct from p_payload then
        raise exception 'Sprzeczna treść tej samej wersji statusu' using errcode = '23505';
    end if;
    return jsonb_build_object('accepted', existing.revision = incoming_revision,
                              'duplicate', existing.revision = incoming_revision,
                              'current_revision', existing.revision);
end;
$$;

create or replace function public.collector_post_summary(
    p_installation_id text, p_kind text, p_payload jsonb
) returns jsonb language plpgsql security definer set search_path = '' as $$
declare
    incoming_id text;
    incoming_object text;
    incoming_revision bigint;
    existing_message public.collector_messages%rowtype;
    existing_summary public.collector_summaries%rowtype;
begin
    if auth.uid() is null or not exists (
        select 1 from public.installation_owners
        where installation_id = p_installation_id and owner_uid = auth.uid()
    ) then
        raise exception 'Brak dostępu do instalacji' using errcode = '42501';
    end if;
    if jsonb_typeof(p_payload) is distinct from 'object' or coalesce(trim(p_kind), '') = ''
       or coalesce(trim(p_payload->>'message_id'), '') = ''
       or coalesce(trim(p_payload->>'object_id'), '') = ''
       or coalesce(p_payload->>'revision', '') !~ '^[1-9][0-9]*$' then
        raise exception 'Wymagane kind, message_id, object_id i dodatnia revision' using errcode = '22023';
    end if;
    incoming_id := p_payload->>'message_id';
    incoming_object := p_payload->>'object_id';
    incoming_revision := (p_payload->>'revision')::bigint;
    insert into public.collector_messages (installation_id, message_id, kind, object_id, revision, payload)
        values (p_installation_id, incoming_id, p_kind, incoming_object, incoming_revision, p_payload)
        on conflict (installation_id, message_id) do nothing;
    if not found then
        select * into existing_message from public.collector_messages
            where installation_id = p_installation_id and message_id = incoming_id;
        if existing_message.kind is distinct from p_kind or existing_message.payload is distinct from p_payload then
            raise exception 'Sprzeczna treść tej samej wiadomości' using errcode = '23505';
        end if;
        return jsonb_build_object('accepted', existing_message.accepted, 'duplicate', true);
    end if;
    insert into public.collector_summaries (installation_id, kind, object_id, revision, payload)
        values (p_installation_id, p_kind, incoming_object, incoming_revision, p_payload)
        on conflict (installation_id, kind, object_id) do update set
            revision = excluded.revision, payload = excluded.payload, updated_at = now()
            where public.collector_summaries.revision < excluded.revision;
    if found then
        update public.collector_messages set accepted = true
            where installation_id = p_installation_id and message_id = incoming_id;
        return jsonb_build_object('accepted', true, 'duplicate', false);
    end if;
    select * into existing_summary from public.collector_summaries
        where installation_id = p_installation_id and kind = p_kind and object_id = incoming_object for update;
    if existing_summary.revision = incoming_revision and
       (existing_summary.payload - 'message_id') is distinct from (p_payload - 'message_id') then
        raise exception 'Sprzeczna treść tej samej wersji podsumowania' using errcode = '23505';
    end if;
    update public.collector_messages set accepted = (existing_summary.revision = incoming_revision)
        where installation_id = p_installation_id and message_id = incoming_id;
    return jsonb_build_object('accepted', existing_summary.revision = incoming_revision,
                              'duplicate', existing_summary.revision = incoming_revision,
                              'current_revision', existing_summary.revision);
end;
$$;

revoke all on function public.collector_acknowledge(text, uuid, text, jsonb) from public, anon, authenticated;
revoke all on function public.collector_publish_status(text, jsonb) from public, anon, authenticated;
revoke all on function public.collector_post_summary(text, text, jsonb) from public, anon, authenticated;
grant execute on function public.collector_acknowledge(text, uuid, text, jsonb) to authenticated;
grant execute on function public.collector_publish_status(text, jsonb) to authenticated;
grant execute on function public.collector_post_summary(text, text, jsonb) to authenticated;

commit;
