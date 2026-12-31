-- Disposable local demo only. Never grant these cross-customer permissions to web clients.
create role demo_writer;
alter table cart_items add constraint local_pack_cap check(quantity between 1 and 50);
grant usage on schema pickles_demo to demo_writer;
grant usage on all sequences in schema pickles_demo to demo_writer;
grant select on products, product_variants, inventory,delivery_rules,coupons,passkeys to demo_writer;
grant update(stock) on inventory to demo_writer;
grant update(price_inr) on product_variants to demo_writer;
grant update(name) on products to demo_writer;
alter table delivery_rules add column revision bigint not null default 1;
grant update(fee,free_over,revision) on delivery_rules to demo_writer;
grant update(enabled) on coupons to demo_writer;
grant select,insert on users,orders,order_items,stock_movements,order_events,payments,payment_events,coupon_redemptions to demo_writer;
grant update(name) on users to demo_writer;
grant update(status) on orders to demo_writer;
grant update(state) on payments to demo_writer;
grant update(reversed) on coupon_redemptions to demo_writer;
grant select,insert,update on sessions,addresses,carts to demo_writer;
grant select,insert,update,delete on cart_items to demo_writer;
do $$ declare t text; begin
foreach t in array array['products','product_variants','inventory','delivery_rules','coupons','passkeys','users','orders','order_items','stock_movements','order_events','payments','payment_events','coupon_redemptions','sessions','addresses','carts','cart_items'] loop
execute format('create policy local_service on %I to demo_writer using(true) with check(true)',t);
end loop;end $$;
grant select,insert,delete on wishlist_items,challenges to demo_writer;
grant select,insert,update on subscriptions,subscription_deliveries,reviews to demo_writer;
grant select on plans,plan_slots,slot_options,loyalty_entries to demo_writer;
grant update(name) on plans to demo_writer;
grant insert on loyalty_entries,passkeys to demo_writer;
grant update(sign_count,last_used_at) on passkeys to demo_writer;
do $$ declare t text; begin
foreach t in array array['wishlist_items','challenges','subscriptions','subscription_deliveries','reviews','plans','plan_slots','slot_options','loyalty_entries'] loop
execute format('create policy local_service on %I to demo_writer using(true) with check(true)',t);
end loop;end $$;

-- Local editor. Keep sanitized photos in the disposable cluster.
alter table products add column revision bigint not null default 0;
create sequence editor_id start 16;
grant usage on sequence editor_id to demo_writer;
alter table product_images add column preview_bytes bytea;
create policy local_service on product_images to demo_writer using(true) with check(true);
grant select, insert, delete, update(is_cover,variant_id,alt_text,source) on product_images to demo_writer;
grant insert on products,product_variants,inventory to demo_writer;
grant update(description,category,food_type,ingredients,allergens,is_active,archived_at,revision) on products to demo_writer;

-- Local customer profile and address book.
grant update(phone) on users to demo_writer;
grant delete on addresses to demo_writer;
alter table addresses add column revision bigint not null default 1;

-- Only the hash of the current one-time owner code is persisted.
alter table users add column recovery_digest bytea
    check (recovery_digest is null or (account_role='owner' and length(recovery_digest)=32));
grant update(recovery_digest) on users to demo_writer;
grant update(revoked_at) on passkeys to demo_writer;

-- Disposable owner campaign editor.
alter table coupons add column revision bigint not null default 1;
grant insert on coupons to demo_writer;
grant update(kind,value,minimum,valid,total_limit,per_user,revision) on coupons to demo_writer;

-- Customer recovery is separate from owner credentials.
alter table users add column customer_recovery bytea
 check (customer_recovery is null or (account_role='customer' and length(customer_recovery)=32));
grant update(password_hash,customer_recovery) on users to demo_writer;
