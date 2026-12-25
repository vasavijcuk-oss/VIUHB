"""Ranking only: never bypass the signal, exposure or risk gates."""
def experience(c,s,m,side,p,mode):
    row=c.execute('SELECT n,h FROM pairs7 WHERE s=? AND m=?',(s,m)).fetchone()
    n,h=row or (0,0)
    # Shrink tiny samples toward the current forecast; don't treat 1/1 as 100% evidence.
    accuracy=(h+50*p)/(n+50) if n else p
    if mode:
        k,roi=c.execute("""SELECT count(*),avg(max(-.25,min(.25,roi))) FROM
          (SELECT roi FROM lessons15 WHERE mode=? AND s=? AND m=? AND side=?
           ORDER BY sold DESC LIMIT 50)""",(mode,s,m,side)).fetchone()
    else:k,roi=0,None
    adjustment=max(-.05,min(.05,roi or 0))*k/(k+15)
    score=.65*p+.35*accuracy+adjustment
    reason=f"Інтервал {m} хв · AI {p:.1%} · перевірено {n}"
    if n:reason+=f" · точність {h/n:.1%}"
    reason+=f" · чистий ROI {roi:.2%} ({k} угод)" if k and roi is not None else " · недостатньо історії угод"
    return score,reason
