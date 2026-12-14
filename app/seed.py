"""Small, fictitious example workspace. Loaded only in explicit demo mode."""

from .model import Definition
from .store import log, now, publish, put, uid


def populate(db):
    catalog = {}

    def add(kind, code, name, desc, domain="交易域", owner="林晓", level=1, **kw):
        base = {
            "kind": kind,
            "code": code,
            "name": name,
            "description": desc,
            "domain": domain,
            "owner": owner,
            "level": level,
            "version": 0,
            "aliases": [],
            "origin": "正向定义",
        }
        base.update(kw)
        base["bindings"] = {s: 1 for s in base.get("sources", [])}
        catalog[code] = publish(db, base, "陈明")

    def table(code, name, engine, source, columns, domain="交易域", level=1):
        cols = [
            dict(zip(("name", "type", "comment"), item.split(":")))
            for item in columns.split()
        ]
        add(
            "table",
            code,
            name,
            "记录" + name + "，用于" + domain + "统计分析。",
            domain,
            "李文博",
            level,
            columns=cols,
            engine=engine,
            origin=source,
        )

    table(
        "dwd.payment",
        "支付明细表",
        "Hive",
        "离线数据湖",
        "order_id:BIGINT:订单编号 pay_amount:DECIMAL(18,2):支付金额 pay_status:STRING:支付状态 pay_time:TIMESTAMP:支付时间 channel:STRING:销售渠道 region:STRING:所属地区 user_id:BIGINT:用户编号",
    )
    table(
        "ads.trade_order",
        "订单汇总表",
        "StarRocks",
        "实时分析集群",
        "dt:DATE:统计日期 gmv:DECIMAL:交易额 orders:INT:订单数 region:VARCHAR:所属地区",
    )
    table(
        "dwd.refund",
        "退款明细表",
        "Hive",
        "离线数据湖",
        "order_id:BIGINT:订单编号 refund_amount:DECIMAL:退款金额 status:STRING:退款状态 refund_time:TIMESTAMP:退款时间",
    )
    table(
        "events.pageview",
        "页面访问日志",
        "ClickHouse",
        "用户行为集群",
        "dt:Date:日期 user_id:UInt64:用户编号 session_id:String:会话编号 page_id:String:页面编号",
        "用户域",
    )
    table(
        "crm.member",
        "会员信息表",
        "PostgreSQL",
        "会员中心",
        "id:BIGINT:会员编号 registered_at:TIMESTAMP:注册时间 level:TEXT:会员等级",
        "用户域",
        2,
    )
    table(
        "erp.goods",
        "商品信息表",
        "MySQL",
        "商品管理系统",
        "sku_id:INT:商品编码 category:VARCHAR:商品类目 price:DECIMAL:建议售价",
        "商品域",
    )
    table(
        "fin.ledger",
        "结算流水表",
        "PostgreSQL",
        "财务核算系统",
        "dt:DATE:结算日期 amount:DECIMAL:结算金额",
        "财务域",
        3,
    )

    def metric(code, name, desc, formula, unit="元", aliases=None, sources=None, **kw):
        sources = sources or ["dwd.payment"]
        default = {
            "grain": "日",
            "time_field": {
                "dwd.payment": "pay_time",
                "dwd.refund": "refund_time",
                "events.pageview": "dt",
                "fin.ledger": "dt",
            }.get(sources[0], ""),
            "dimensions": ["销售渠道", "所属地区"],
            "filters": "pay_status = 'SUCCESS'" if sources == ["dwd.payment"] else "",
            "metric_type": "原子指标",
        }
        add(
            "metric",
            code,
            name,
            desc,
            formula=formula,
            unit=unit,
            aliases=aliases or [],
            sources=sources,
            **{**default, **kw},
        )

    metric(
        "pay_amount",
        "支付金额",
        "按支付成功时间统计订单实付金额之和，包含后续发生退款的订单。",
        "SUM(pay_amount)",
        aliases=["GMV", "成交额", "交易金额"],
    )
    metric(
        "pay_orders",
        "支付订单数",
        "统计周期内支付成功的去重订单数量。",
        "COUNT(DISTINCT order_id)",
        "笔",
        ["成交订单数", "支付单量"],
    )
    metric(
        "pay_aov",
        "支付客单价",
        "支付金额与支付订单数的比值。订单数为零时不计算。",
        "SUM(pay_amount) / NULLIF(COUNT(DISTINCT order_id), 0)",
        aliases=["客单价", "AOV"],
        metric_type="复合指标",
    )
    metric(
        "pay_users",
        "支付用户数",
        "统计周期内至少有一笔支付成功记录的去重用户数。",
        "COUNT(DISTINCT user_id)",
        "人",
        ["购买人数"],
    )
    metric(
        "refund_amount",
        "退款金额",
        "统计周期内退款成功的总金额，按退款成功日计入。",
        "SUM(refund_amount)",
        sources=["dwd.refund"],
        filters="status = 'SUCCESS'",
        aliases=["成功退款额"],
        dimensions=[],
    )
    metric(
        "net_amount",
        "净支付金额",
        "当日成功支付金额扣除当日成功退款的金额，两个来源分别按日汇总后相减。",
        "pay_amount - refund_amount",
        sources=["pay_amount", "refund_amount"],
        metric_type="复合指标",
        aliases=["净成交额"],
        dimensions=[],
    )
    metric(
        "daily_users",
        "日活跃用户数",
        "当日有页面访问记录的去重用户数。",
        "COUNT(DISTINCT user_id)",
        "人",
        ["DAU", "日活"],
        ["events.pageview"],
        domain="用户域",
        dimensions=["页面编号"],
        owner="许佳",
    )
    metric(
        "settlement",
        "结算金额",
        "按结算日期归集的入账金额。",
        "SUM(amount)",
        sources=["fin.ledger"],
        domain="财务域",
        level=3,
        dimensions=[],
        owner="周予",
    )
    add(
        "dimension",
        "channel",
        "销售渠道",
        "订单成交的渠道，例如小程序、App、线下门店。",
        aliases=["渠道", "下单渠道"],
    )
    add(
        "dimension",
        "region",
        "所属地区",
        "按收货地址划分的订单地区。",
        aliases=["区域", "地区", "大区"],
    )
    add(
        "term",
        "paid",
        "支付成功",
        "支付平台确认扣款成功，对应状态 SUCCESS。",
        aliases=["已支付", "付款成功"],
    )
    add(
        "term",
        "active_user",
        "活跃用户",
        "统计窗口内至少访问过一次页面的用户。",
        "用户域",
        aliases=["活跃访客"],
    )
    add(
        "report",
        "trade_daily",
        "交易经营日报",
        "交易团队使用的日度经营报表，按渠道和地区展示支付趋势。",
        origin="帆软",
        owner="陈逸",
    )
    add(
        "report",
        "user_board",
        "用户增长看板",
        "按日统计访问行为与活跃用户。",
        "用户域",
        origin="SmartBI",
        owner="许佳",
    )
    add(
        "service",
        "trade_api",
        "交易分析服务",
        "向经营看板提供分渠道的支付金额汇总。",
        origin="Python + SQL",
        owner="李文博",
    )

    def link(s, t, label, note="", threshold=None):
        k = uid()
        put(
            db,
            "edges",
            k,
            {
                "id": k,
                "src": s,
                "dst": t,
                "label": label,
                "note": note,
                "threshold": threshold,
            },
        )

    link("channel", "pay_amount", "分析维度", "按订单成交渠道拆分")
    link("region", "pay_amount", "分析维度", "按订单收货地区拆分")
    link(
        "pay_orders",
        "pay_amount",
        "计算因子",
        "支付金额 = 支付订单数 × 支付客单价，同一支付范围内计算。",
        5,
    )
    link("pay_aov", "pay_amount", "计算因子", "核对支付订单结构与单均支付金额。", 3)
    link("pay_amount", "trade_daily", "报表引用", "经营概览 · 成交趋势")
    link("pay_amount", "trade_api", "服务引用", "经营分析接口的金额字段")
    link("paid", "pay_orders", "术语解释")
    link("daily_users", "user_board", "报表引用")
    link("active_user", "daily_users", "术语解释")
    for code, name, formula, unit, source, origin, description, domain in [
        (
            "page_views",
            "页面浏览量",
            "COUNT(*)",
            "次",
            "events.pageview",
            "SmartBI · 用户访问分析",
            "统计周期内页面浏览事件总数，重复访问分别计数。",
            "用户域",
        ),
        (
            "refund_orders",
            "退款订单数",
            "COUNT(DISTINCT order_id)",
            "笔",
            "dwd.refund",
            "帆软 · 售后日报",
            "退款成功的去重订单笔数。",
            "交易域",
        ),
        (
            "listing_price",
            "平均标价",
            "AVG(price)",
            "元",
            "erp.goods",
            "Python · 商品查询服务",
            "当前商品的平均建议售价。",
            "商品域",
        ),
    ]:
        k = uid()
        d = Definition(
            code=code,
            name=name,
            formula=formula,
            unit=unit,
            owner="李文博",
            sources=[source],
            description=description,
            grain="日" if domain != "商品域" else "快照",
            origin=origin,
            domain=domain,
            filters="status = 'SUCCESS'" if code == "refund_orders" else "",
        ).model_dump()
        put(
            db,
            "proposals",
            k,
            {
                "id": k,
                "status": "pending",
                "author": "李文博",
                "created": now(),
                "asset": d,
                "bindings": {source: 1},
            },
        )
    log(db, "系统", "初始化", "演示资产与审核任务")
