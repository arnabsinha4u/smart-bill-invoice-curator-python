from __future__ import annotations

from app.db import get_engine

BOOTSTRAP_SQL = """
create extension if not exists pgcrypto;

create schema if not exists smart_bill_invoice_curator;

revoke all on schema smart_bill_invoice_curator from public;
revoke all on schema smart_bill_invoice_curator from anon;
revoke all on schema smart_bill_invoice_curator from authenticated;
revoke all on schema smart_bill_invoice_curator from service_role;

do $$
begin
  if not exists (
    select 1
    from pg_roles
    where rolname = 'smart_bill_invoice_curator_app'
  ) then
    create role smart_bill_invoice_curator_app nologin;
  end if;
end
$$;

grant usage on schema smart_bill_invoice_curator to smart_bill_invoice_curator_app;

create or replace function smart_bill_invoice_curator.set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create table if not exists smart_bill_invoice_curator.invoice_records (
  id uuid primary key default gen_random_uuid(),
  vendor_name text not null check (char_length(btrim(vendor_name)) > 0),
  invoice_number text not null check (char_length(btrim(invoice_number)) > 0),
  invoice_date date not null,
  due_date date,
  category text not null check (
    category in (
      'Software',
      'Utilities',
      'Rent',
      'Travel',
      'Office Supplies',
      'Professional Services',
      'Shipping',
      'Uncategorized'
    )
  ),
  status text not null default 'Draft' check (
    status in ('Verified', 'Pending Review', 'Draft', 'Flagged')
  ),
  currency text not null default 'EUR' check (currency = 'EUR'),
  net_amount numeric(12, 2) not null check (net_amount >= 0),
  tax_amount numeric(12, 2) not null check (tax_amount >= 0),
  gross_amount numeric(12, 2) not null check (gross_amount >= 0),
  confidence numeric(5, 2) not null default 0 check (confidence >= 0 and confidence <= 100),
  source_type text not null default 'upload' check (source_type in ('scan', 'upload')),
  archived boolean not null default false,
  flagged boolean not null default false,
  notes text,
  preview_data_url text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists smart_bill_invoice_curator.invoice_line_items (
  id uuid primary key default gen_random_uuid(),
  invoice_id uuid not null references smart_bill_invoice_curator.invoice_records(id) on delete cascade,
  position integer not null default 0 check (position >= 0),
  description text not null check (char_length(btrim(description)) > 0),
  quantity numeric(12, 3) not null default 1 check (quantity > 0),
  unit_net_amount numeric(12, 2) not null default 0 check (unit_net_amount >= 0),
  net_amount numeric(12, 2) not null check (net_amount >= 0),
  tax_rate numeric(6, 2) not null default 0 check (tax_rate >= 0 and tax_rate <= 100),
  gross_amount numeric(12, 2) not null check (gross_amount >= 0),
  unique (invoice_id, position)
);

drop trigger if exists invoice_records_set_updated_at on smart_bill_invoice_curator.invoice_records;
create trigger invoice_records_set_updated_at
  before update on smart_bill_invoice_curator.invoice_records
  for each row
  execute function smart_bill_invoice_curator.set_updated_at();

create index if not exists invoice_records_invoice_date_idx
  on smart_bill_invoice_curator.invoice_records (invoice_date desc);

create index if not exists invoice_records_archived_idx
  on smart_bill_invoice_curator.invoice_records (archived);

create index if not exists invoice_line_items_invoice_id_idx
  on smart_bill_invoice_curator.invoice_line_items (invoice_id);

comment on schema smart_bill_invoice_curator is
  'Private application schema for Smart Bill Invoice Curator. Base tables are intentionally not exposed through browser-facing roles.';

comment on table smart_bill_invoice_curator.invoice_records is
  'Server-managed invoice headers stored in the private smart_bill_invoice_curator schema.';

comment on table smart_bill_invoice_curator.invoice_line_items is
  'Server-managed invoice line items stored in the private smart_bill_invoice_curator schema.';

revoke all on all tables in schema smart_bill_invoice_curator from public;
revoke all on all tables in schema smart_bill_invoice_curator from anon;
revoke all on all tables in schema smart_bill_invoice_curator from authenticated;
revoke all on all tables in schema smart_bill_invoice_curator from service_role;

grant select, insert, update, delete on all tables in schema smart_bill_invoice_curator to smart_bill_invoice_curator_app;

do $$
begin
  execute format(
    'grant usage on schema smart_bill_invoice_curator to %I',
    current_user
  );

  execute format(
    'grant select, insert, update, delete on all tables in schema smart_bill_invoice_curator to %I',
    current_user
  );
end
$$;

alter default privileges in schema smart_bill_invoice_curator revoke all on tables from public;
alter default privileges in schema smart_bill_invoice_curator revoke all on tables from anon;
alter default privileges in schema smart_bill_invoice_curator revoke all on tables from authenticated;
alter default privileges in schema smart_bill_invoice_curator revoke all on tables from service_role;
alter default privileges in schema smart_bill_invoice_curator grant select, insert, update, delete on tables to smart_bill_invoice_curator_app;
"""


def initialize_database() -> None:
    engine = get_engine()
    if engine is None:
        return
    connection = engine.raw_connection()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute(BOOTSTRAP_SQL)
        finally:
            cursor.close()
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
