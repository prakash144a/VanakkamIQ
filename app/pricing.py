"""VanakkamIQ pricing (decided 2026-12-07, revised 2026-12-08): one plan, the first month's plan fee waived, then pay
as you go for whatever goes beyond what's included. The pay-as-you-go plan covers months up to $499; beyond that a
business gets a custom price from us (the website shows "reach out for custom pricing" instead of a number).
The website's pricing page, its calculator and its "as you grow" table all read these numbers, so a price change is
made here only.
"""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Pricing:
    plan_cents: int = 999  # per month
    free_months: int = 1  # the plan fee is waived for the first month
    included_minutes: int = 120  # each month
    included_orders: int = 20  # each month (businesses that take orders)
    minute_cents: int = 20  # each minute after the included ones, billed by the second
    order_cents: int = 50  # each order after the included ones
    limit_cents: int = 49900  # the plan covers months up to this; beyond it, a custom price is agreed
    custom_from_cents: int = 30000  # from this monthly bill on, the website suggests asking for a custom price
    free_call_seconds: int = 20  # shorter calls are never counted
    typical_call_minutes: float = 2.5  # only for the page's examples and calculator default

    def as_dict(self) -> dict:
        return asdict(self)


PRICING = Pricing()


@dataclass(frozen=True)
class Bill:
    minutes: float
    orders: int
    plan_cents: int
    extra_minutes: float
    minutes_cents: int
    extra_orders: int
    orders_cents: int
    total_cents: int  # plan + extra minutes + extra orders
    custom: bool  # big enough that a custom price is worth asking for
    over_limit: bool  # beyond what the plan covers: a custom price


def monthly_bill(minutes: float, orders: int = 0, p: Pricing = PRICING, first_month: bool = False) -> Bill:
    """What a business pays for a month with this many call minutes and orders."""
    minutes, orders = max(0.0, float(minutes)), max(0, int(orders))
    plan = 0 if first_month else p.plan_cents
    extra_minutes = max(0.0, minutes - p.included_minutes)
    minutes_cents = round(extra_minutes * p.minute_cents)
    extra_orders = max(0, orders - p.included_orders)
    orders_cents = extra_orders * p.order_cents
    total = plan + minutes_cents + orders_cents
    return Bill(minutes, orders, plan, extra_minutes, minutes_cents, extra_orders, orders_cents, total,
                total >= p.custom_from_cents, total > p.limit_cents)


# The page's "as you grow" table: (call minutes, orders) for a business getting busier.
GROWTH = [(100, 15), (250, 40), (500, 90), (1000, 180), (1500, 280), (3000, 550)]


def growth_table(p: Pricing = PRICING) -> list[dict]:
    rows = []
    for minutes, orders in GROWTH:
        bill = monthly_bill(minutes, orders, p)
        rows.append({"minutes": minutes, "orders": orders, "calls": round(minutes / p.typical_call_minutes),
                     "bill": bill, "no_orders": monthly_bill(minutes, 0, p)})
    return rows


def money(cents: int) -> str:
    """$9.99, $45.99, $349 (whole dollars without cents)."""
    return f"${cents // 100:,}" if cents % 100 == 0 else f"${cents / 100:,.2f}"
