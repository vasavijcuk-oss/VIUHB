"""Per-position estimated net PnL and fee-aware exit levels."""
from decimal import Decimal as D

def amount(v):
    try:
        n=D(str(v))
        if not n.is_finite() or not 0<=n<=1000000 or n and n<D('.01'):
            raise ValueError()
        return n
    except Exception:
        raise ValueError('Ціль і максимальний збиток: 0 (вимкнено) або 0,01–1 000 000 USDT.') from None

def net(entry,exit,qty,sign,fee):
    return qty*(sign*(exit-entry)-fee*(entry+exit))

def level(entry,qty,sign,fee,target):
    # Both fees on notional; target may be negative.
    if entry<=0 or qty<=0 or not 0<=fee<D('.1') or sign not in (-1,1):
        raise ValueError('Некоректні дані для чистого PnL.')
    return (target/qty+(sign+fee)*entry)/(sign-fee)

def levels(entry,qty,sign,fee,target,loss,sl,tp):
    if target:tp=level(entry,qty,sign,fee,target)
    if loss:
        limit=level(entry,qty,sign,fee,-loss)
        sl=max(sl,limit) if sign==1 else min(sl,limit)
    return sl,tp
