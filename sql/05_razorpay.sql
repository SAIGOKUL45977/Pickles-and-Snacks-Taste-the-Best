-- Installed only by the private local cluster. Retain historic simulated methods.
alter table orders drop constraint orders_payment_method_check,
  add constraint orders_payment_method_check check(payment_method in ('COD','UPI','Card','NetBanking','Razorpay'));
alter table payments drop constraint payments_method_check,
  add constraint payments_method_check check(method in ('COD','UPI','Card','NetBanking','Razorpay'));
create table razorpay_attempts (
 ref uuid primary key, customer uuid not null references users(user_id),
 cart uuid not null references carts(id), amount bigint not null check(amount>0),
 quote_digest text not null, coupon text, contact jsonb, key_id text not null,
 remote_id text unique, payment_id text unique, local_id text unique references orders(order_id),
 state text not null check(state in ('creating','open','closed','ordered','refund_due','refunded')),
 created_at timestamptz default now() not null
);
create unique index one_pending on razorpay_attempts(cart) where state in ('open','creating');
alter table razorpay_attempts enable row level security;
revoke all on razorpay_attempts from public;
grant select,insert,update on razorpay_attempts to demo_writer;
create policy local_service on razorpay_attempts to demo_writer using(true) with check(true);
