-- Memoria entre llamadas. Sin nombres, teléfonos, direcciones ni transcripciones.
create extension if not exists vector;

create table if not exists caller (
    caller_id text primary key,
    language text not null,
    voice_id text,
    pace text,
    updated_at timestamptz not null default now()
);

create table if not exists past_case (
    case_id uuid primary key,
    caller_id text not null references caller on delete cascade,
    pack_id text not null,
    leaf text,
    task_status text not null,
    order_numbers text[] not null default '{}',
    closed_at timestamptz not null
);
create index if not exists past_case_caller on past_case (caller_id, pack_id, closed_at desc);

create table if not exists turn_example (
    id uuid primary key,
    pack_id text not null,
    role text not null,
    language text not null,
    leaf text,
    said text not null,
    reply text not null,
    embedding vector(384) not null,
    approved boolean not null default false
);
create index if not exists turn_example_pack on turn_example (pack_id) where approved;
