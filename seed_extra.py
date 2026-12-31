def extras(q):
    q("""insert into users(user_id,name,email,account_role,created_at)
        values(gen_random_uuid(),'Shop owner','owner@example.invalid','owner',now())""")
    q("""insert into coupons(code,kind,value,valid,total_limit,per_user,enabled)
         values('JAADI10','percent',10,tstzrange(null,null),100,1,true)""")
    def pack(sku):
        return q("select variant_id from product_variants where sku=%s",('JC-'+sku+'-250',)).fetchone()[0]
    for code,label,price,qty in [('weekly','Weekly Box',29900,1),('monthly','Monthly Hamper',99900,4),('seasonal','Seasonal Special',149900,6)]:
        for diet,base,swap in [('Veg','AVK','GIN'),('Non-Veg','CHK','PRW')]:
            plan=q("insert into plans(code,name,price,diet,version) values(%s,%s,%s,%s,1) returning id",(code,label,price,diet)).fetchone()[0]
            for item,n in [(base,qty),('MIX',max(1,qty//2))]:
                slot=q("insert into plan_slots(plan,variant,qty,price_group) values(%s,%s,%s,%s) returning id",(plan,pack(item),n,item)).fetchone()[0]
                if item==base:
                    q("insert into slot_options values(%s,%s,now())",(slot,pack(swap)))
