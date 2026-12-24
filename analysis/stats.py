# -*- coding: utf-8 -*-
"""stats.py — สถิติที่ใช้ในรายงาน (ใช้ numpy อย่างเดียว ไม่พึ่ง scipy)

ฟังก์ชันหลัก
  describe(x)               n, ค่าเฉลี่ย, SD, ช่วงเชื่อมั่น 95% ของค่าเฉลี่ย (แจกแจง t)
  welch(off, on)            Welch t-test (ไม่สมมติว่าความแปรปรวนสองกลุ่มเท่ากัน) → t, df, p สองทาง
  hedges_g(off, on)         ขนาดผล (effect size) แบบแก้ bias ของตัวอย่างน้อย
  pct_reduction(off, on)    ลดลงกี่ % = (ค่าเฉลี่ย OFF − ค่าเฉลี่ย ON) / ค่าเฉลี่ย OFF × 100
  ratio(off, on)            OFF/ON (เช่น "เร็วขึ้นกี่เท่า")
  ratio_ci(off, on)         ช่วงเชื่อมั่น 95% ของ R = mean_OFF/mean_ON แบบ log-ratio t-interval (delta method + df แบบ Welch)
                            → ใช้ทั้งกับ OFF/ON และ % ลดลง = 100·(1 − 1/R) (แปลงที่ปลายช่วง)
  compare(off, on)          รวมทุกอย่างข้างบนเป็น dict เดียว (ใช้ในตารางสถิติของรายงาน)

ทำไมไม่ใช้ bootstrap แล้ว: percentile bootstrap ของอัตราส่วนค่าเฉลี่ยครอบค่าจริงแค่ ~77–80% (n = 3), ~82–86% (n = 4),
~87–90% (n = 5) ทั้งที่ติดป้าย 95% (จำลองซ้ำหลายร้อยครั้ง) · log-ratio t-interval ได้ ~92–97% ตั้งแต่ n = 2–8
  สูตร: R = m1/m2, u1 = s1²/(n1·m1²), u2 = s2²/(n2·m2²), se = √(u1+u2), ν = (u1+u2)²/(u1²/(n1−1) + u2²/(n2−1)),
        CI = R·exp(±t(0.975, ν)·se) · ต้องมี m1, m2 > 0 และ n ≥ 2 ทั้งสองฝั่ง (ไม่งั้นแสดง –)
  ยังเป็น "ค่าประมาณ" (สมมติว่าค่าเฉลี่ยแต่ละฝั่งแจกแจงประมาณปกติ) ไม่ใช่ช่วงแม่นตรง

p-value มาจาก Student-t CDF ที่เขียนเอง: regularized incomplete beta แบบ continued fraction (Lentz)
    p (สองทาง) = I_x(df/2, 1/2),  x = df / (df + t²)
ไม่มีค่าไหนที่คำนวณไม่ได้แล้วเดาเอา: ข้อมูลไม่พอ (เช่น n < 2) → คืน NaN พร้อมเหตุผลใน 'why'
SD ที่ต่างจาก 0 แค่ระดับ round-off (ค่าทั้งกลุ่มเท่ากัน เช่น 0.4, 0.4, 0.4) ถือเป็น 0 (กัน t/g ระดับ 10^17)

ทดสอบตัวเอง:  python analysis/stats.py     (เทียบ p-value กับค่าอ้างอิง + อินทิกรัล pdf แบบตัวเลข + จำลอง coverage ของช่วงเชื่อมั่น)
"""
import math
import sys

import numpy as np

NAN = float('nan')
CI_LEVEL = 0.95
REL_ZERO = 1e-9         # SD ≤ 1e-9·max(|ค่าเฉลี่ย|, 1) ถือว่าเป็น 0 (เศษจากการปัดของเลขฐานสอง)


# ------------------------------------------------------------------ helpers
def clean(x):
    """แปลงเป็น numpy float array แล้วทิ้ง NaN/inf/None (รับ list, numpy, pandas Series)."""
    if x is None:
        return np.zeros(0)
    if hasattr(x, 'to_numpy'):
        try:
            x = x.to_numpy(dtype=float, na_value=np.nan)
        except TypeError:
            x = x.to_numpy()
    try:
        a = np.asarray(x, dtype=float).ravel()
    except (TypeError, ValueError):
        a = np.array([_to_float(v) for v in np.ravel(np.asarray(x, dtype=object))], dtype=float)
    return a[np.isfinite(a)]


def _to_float(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return NAN
    return f


def finite(v):
    try:
        return v is not None and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def lr_mean(a):
    """ค่าเฉลี่ยแบบบวกจากซ้ายไปขวา (ลำดับเดียวกับ a.reduce((s, v) => s + v, 0) / a.length ในหน้าเว็บ)
    np.mean บวกแบบ pairwise → ค่าที่ตกตรงจุดปัดของ toFixed อาจพิมพ์ต่างจากเว็บ 1 หลัก (n ≥ 8)"""
    s_ = 0.0
    n = 0
    for v in np.asarray(a, dtype=float).ravel():
        s_ += float(v)
        n += 1
    return s_ / n if n else NAN


def var1(a):
    """ความแปรปรวนแบบหาร n − 1 · ค่าที่ต่างจาก 0 แค่ระดับ round-off (ค่าทั้งกลุ่มเท่ากัน) → 0.0 · n < 2 → NaN"""
    a = np.asarray(a, dtype=float)
    if len(a) < 2:
        return NAN
    m = lr_mean(a)
    v = float(np.sum((a - m) ** 2)) / (len(a) - 1)
    tol = REL_ZERO * max(abs(m), 1.0)
    return 0.0 if v <= tol * tol else v


# ------------------------------------------------------------------ Student-t distribution (no scipy)
def _betacf(a, b, x, maxit=20000, eps=1e-15):
    """continued fraction ของ incomplete beta (Numerical Recipes §6.4, วิธี Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, maxit + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < eps:
            break
    return h


def betainc(a, b, x):
    """regularized incomplete beta I_x(a, b) สำหรับ a, b > 0 และ 0 ≤ x ≤ 1."""
    if not (a > 0 and b > 0) or not finite(x):
        return NAN
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    bt = math.exp(lbt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_p_two_sided(t, df):
    """p-value สองทางของ Student-t: P(|T| ≥ |t|) = I_{df/(df+t²)}(df/2, 1/2)."""
    if not finite(df) or df <= 0 or t is None or (isinstance(t, float) and math.isnan(t)):
        return NAN
    t = float(t)
    if math.isinf(t):
        return 0.0
    x = df / (df + t * t)
    p = betainc(df / 2.0, 0.5, x)
    return min(1.0, max(0.0, p))


def t_cdf(t, df):
    """P(T ≤ t)."""
    p2 = t_p_two_sided(t, df)
    if not finite(p2):
        return NAN
    return 1.0 - p2 / 2.0 if t >= 0 else p2 / 2.0


def t_ppf(q, df):
    """ค่า t ที่ P(T ≤ t) = q (หาด้วย bisection บน t_cdf)."""
    if not finite(df) or df <= 0 or not (0.0 < q < 1.0):
        return NAN
    if q == 0.5:
        return 0.0
    if q < 0.5:
        return -t_ppf(1.0 - q, df)
    lo, hi = 0.0, 1.0
    while t_cdf(hi, df) < q:
        lo, hi = hi, hi * 2.0
        if hi > 1e12:
            return math.inf
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < q:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-13 * max(1.0, hi):
            break
    return 0.5 * (lo + hi)


# ------------------------------------------------------------------ descriptive
def describe(x):
    """n, mean, sd (n−1), se, 95% CI ของค่าเฉลี่ย (t), median, min, max — NaN-safe."""
    a = clean(x)
    n = int(len(a))
    out = dict(n=n, mean=NAN, sd=NAN, se=NAN, ci_lo=NAN, ci_hi=NAN, median=NAN, min=NAN, max=NAN)
    if n == 0:
        return out
    m = lr_mean(a)
    out.update(mean=m, median=float(np.median(a)), min=float(np.min(a)), max=float(np.max(a)))
    if n >= 2:
        sd = math.sqrt(var1(a))
        se = sd / math.sqrt(n)
        tq = t_ppf(0.975, n - 1)
        out.update(sd=sd, se=se, ci_lo=m - tq * se, ci_hi=m + tq * se)
    return out


# ------------------------------------------------------------------ two-group comparison (OFF vs ON)
def welch(off, on):
    """Welch t-test สองทาง: t = (mean_off − mean_on)/√(s1²/n1 + s2²/n2), df แบบ Welch–Satterthwaite."""
    a, b = clean(off), clean(on)
    n1, n2 = len(a), len(b)
    out = dict(t=NAN, df=NAN, p=NAN, diff=NAN, se=NAN, why='')
    if n1 and n2:
        out['diff'] = lr_mean(a) - lr_mean(b)
    if n1 < 2 or n2 < 2:
        out['why'] = 'n<2'
        return out
    v1, v2 = var1(a), var1(b)
    s1, s2 = v1 / n1, v2 / n2
    se2 = s1 + s2
    if se2 <= 0:
        out['why'] = 'SD=0 ทั้งสองกลุ่ม'
        return out
    se = math.sqrt(se2)
    t = out['diff'] / se
    df = se2 * se2 / ((s1 * s1) / (n1 - 1) + (s2 * s2) / (n2 - 1))
    out.update(t=t, df=df, se=se, p=t_p_two_sided(t, df))
    return out


def hedges_g(off, on):
    """Hedges g = J·(mean_off − mean_on)/s_pooled, J = 1 − 3/(4(n1+n2) − 9). บวก = ON น้อยกว่า OFF."""
    a, b = clean(off), clean(on)
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return NAN
    v1, v2 = var1(a), var1(b)
    sp = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2))
    if sp <= 0:
        return NAN
    j = 1.0 - 3.0 / (4.0 * (n1 + n2) - 9.0)
    return j * (lr_mean(a) - lr_mean(b)) / sp


def _red(m_off, m_on):
    with np.errstate(divide='ignore', invalid='ignore'):
        return (m_off - m_on) / m_off * 100.0


def pct_reduction(off, on):
    a, b = clean(off), clean(on)
    if not len(a) or not len(b):
        return NAN
    m1 = lr_mean(a)
    if m1 == 0:
        return NAN
    return float(_red(m1, lr_mean(b)))


def ratio(off, on):
    a, b = clean(off), clean(on)
    if not len(a) or not len(b):
        return NAN
    m2 = lr_mean(b)
    if m2 <= 0:
        return NAN
    return lr_mean(a) / m2


def ratio_ci(off, on, level=CI_LEVEL):
    """ช่วงเชื่อมั่นของ R = mean_off/mean_on แบบ log-ratio t-interval (delta method, df แบบ Welch–Satterthwaite)
    คืน (lo, hi, why) · lo/hi = NaN พร้อมเหตุผลเมื่อคำนวณไม่ได้"""
    a, b = clean(off), clean(on)
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return NAN, NAN, 'n<2'
    m1, m2 = lr_mean(a), lr_mean(b)
    if not (m1 > 0 and m2 > 0):
        return NAN, NAN, 'ค่าเฉลี่ย ≤ 0'
    u1, u2 = var1(a) / (n1 * m1 * m1), var1(b) / (n2 * m2 * m2)
    se2 = u1 + u2
    if se2 <= 0:
        return NAN, NAN, 'SD=0 ทั้งสองกลุ่ม'
    nu = se2 * se2 / ((u1 * u1) / (n1 - 1) + (u2 * u2) / (n2 - 1))
    tq = t_ppf(0.5 + level / 2.0, nu)
    if not finite(tq):
        return NAN, NAN, 'df เล็กเกินไป'
    r, h = m1 / m2, tq * math.sqrt(se2)
    return r * math.exp(-h), r * math.exp(h), ''


def compare(off, on, key='', want_ratio=True, ratio_floor=None):
    """สรุป OFF vs ON ของ metric เดียว: describe ทั้งสองฝั่ง + % ลดลง (CI) + OFF/ON (CI) + Welch + Hedges g.
    ช่วงเชื่อมั่นของ % ลดลง และ OFF/ON มาจาก ratio_ci ตัวเดียวกัน (% = 100·(1 − 1/R) ที่ปลายช่วง)
    ratio_floor: กันหารศูนย์แบบเดียวกับเว็บ (เช่น max(ON, 0.1) ในตาราง 'หยุดแกว่งที่') — ถ้าค่าเฉลี่ย ON ≤ floor
    อัตราส่วนเป็นแค่ "อย่างน้อย" จึงไม่ให้ช่วงเชื่อมั่น · key ไม่ได้ใช้แล้ว (เหลือไว้ให้โค้ดเดิมเรียกได้)"""
    a, b = clean(off), clean(on)
    do, dn = describe(a), describe(b)
    out = {}
    for k, v in do.items():
        out[k + '_off'] = v
    for k, v in dn.items():
        out[k + '_on'] = v
    out['diff'] = do['mean'] - dn['mean'] if do['n'] and dn['n'] else NAN
    out['pct_red'] = pct_reduction(a, b)
    lo, hi, why = ratio_ci(a, b)
    out.update(pct_red_lo=100.0 * (1.0 - 1.0 / lo) if finite(lo) else NAN,
               pct_red_hi=100.0 * (1.0 - 1.0 / hi) if finite(hi) else NAN, ci_why=why)
    if want_ratio:
        if ratio_floor is not None:
            fl = float(ratio_floor)
            m2 = max(dn['mean'], fl) if dn['n'] else NAN
            out['ratio'] = do['mean'] / m2 if do['n'] and finite(m2) and m2 > 0 else NAN
            if dn['n'] and finite(dn['mean']) and dn['mean'] <= fl:
                lo = hi = NAN
                out['ci_why'] = 'ON ≤ %g (หารด้วย %g แบบเว็บ)' % (fl, fl)
        else:
            out['ratio'] = ratio(a, b)
        out.update(ratio_lo=lo, ratio_hi=hi)
    else:
        out.update(ratio=NAN, ratio_lo=NAN, ratio_hi=NAN)
    w = welch(a, b)
    out.update(t=w['t'], df=w['df'], p=w['p'], welch_why=w['why'], g=hedges_g(a, b))
    return out


# ------------------------------------------------------------------ self-test
def _t_pdf(x, df):
    c = math.lgamma((df + 1) / 2.0) - math.lgamma(df / 2.0) - 0.5 * math.log(df * math.pi)
    return math.exp(c - (df + 1) / 2.0 * math.log1p(x * x / df))


def _p_by_integration(t, df, n=20000):
    """p สองทางจากการอินทิเกรต pdf ด้วย Simpson (คนละวิธีกับ betainc โดยสิ้นเชิง): p = 1 − 2∫₀^|t| pdf."""
    t = abs(t)
    if t == 0:
        return 1.0
    h = t / n
    s = _t_pdf(0.0, df) + _t_pdf(t, df)
    for i in range(1, n):
        s += (4 if i % 2 else 2) * _t_pdf(i * h, df)
    return 1.0 - 2.0 * s * h / 3.0


def selftest(verbose=True):
    checks = []

    def ok(name, got, want, tol):
        good = finite(got) and abs(got - want) <= tol
        checks.append((name, got, want, good))
        if verbose:
            print('  %-4s %-46s got %.10g  want %.10g' % ('OK' if good else 'FAIL', name, got, want))
        return good

    # 1) ค่าอ้างอิงจากตาราง t (โจทย์กำหนด)
    ok('p two-sided t=2.0 df=10', t_p_two_sided(2.0, 10), 0.0734, 5e-5)
    ok('p two-sided t=3.5 df=4', t_p_two_sided(3.5, 4), 0.0249, 5e-5)
    ok('t_ppf(0.975, 10)', t_ppf(0.975, 10), 2.228139, 1e-5)
    ok('t_ppf(0.975, 4)', t_ppf(0.975, 4), 2.776445, 1e-5)
    ok('t_ppf(0.975, 1)', t_ppf(0.975, 1), 12.706205, 1e-5)
    # 2) สูตรปิด: df=1 (Cauchy) และ df=2
    for t in (0.3, 1.0, 2.5, 10.0):
        ok('df=1 exact, t=%g' % t, t_p_two_sided(t, 1), 1 - 2 / math.pi * math.atan(t), 1e-12)
        ok('df=2 exact, t=%g' % t, t_p_two_sided(t, 2), 1 - t / math.sqrt(2 + t * t), 1e-12)
    # 3) เทียบกับการอินทิเกรต pdf แบบตัวเลข (อิสระจาก betainc) รวม df ไม่เป็นจำนวนเต็ม (Welch)
    for t, df in ((2.0, 10), (3.5, 4), (0.7, 3.3), (2.25144, 5.5208), (4.1, 17.9), (1.2, 60.0), (6.0, 2.4)):
        ok('betainc vs Simpson t=%g df=%g' % (t, df), t_p_two_sided(t, df), _p_by_integration(t, df), 1e-9)
    # 4) df ใหญ่ → ปกติ
    ok('df=1e4 ~ normal, t=1.96', t_p_two_sided(1.96, 1e4), math.erfc(1.96 / math.sqrt(2)), 2e-4)
    ok('t=0 → p=1', t_p_two_sided(0.0, 7), 1.0, 0)
    # 5) Welch + Hedges g เทียบการคำนวณมือ: a=[1,2,3,4], b=[2,4,6,8,10]
    w = welch([1, 2, 3, 4], [2, 4, 6, 8, 10])
    ok('Welch t', w['t'], -3.5 / math.sqrt(5 / 3 / 4 + 10 / 5), 1e-12)
    se2 = 5 / 3 / 4 + 2.0
    ok('Welch df', w['df'], se2 ** 2 / ((5 / 3 / 4) ** 2 / 3 + 2.0 ** 2 / 4), 1e-12)
    ok('Welch p vs Simpson', w['p'], _p_by_integration(w['t'], w['df']), 1e-9)
    ok('Hedges g', hedges_g([1, 2, 3, 4], [2, 4, 6, 8, 10]),
       (1 - 3 / 27) * (2.5 - 6) / math.sqrt((3 * 5 / 3 + 4 * 10) / 7), 1e-12)
    # 6) NaN-safe + กรณีคำนวณไม่ได้
    d = describe([float('nan'), 1.0, 2.0, None])
    ok('describe ignores NaN/None (n)', d['n'], 2, 0)
    ok('describe mean', d['mean'], 1.5, 1e-15)
    ok('describe CI hi (n=2)', d['ci_hi'], 1.5 + t_ppf(0.975, 1) * math.sqrt(0.5) / math.sqrt(2), 1e-9)
    ok('welch n<2 → NaN p', 1.0 if math.isnan(welch([1.0], [2.0, 3.0])['p']) else 0.0, 1.0, 0)
    ok('welch SD=0 both → NaN', 1.0 if math.isnan(welch([1, 1], [2, 2])['p']) else 0.0, 1.0, 0)
    # 7) SD = 0 แบบ round-off (ค่าทั้งกลุ่มเท่ากันแต่เป็นเลขฐานสองไม่ลงตัว) → ถือว่า 0 → – ไม่ใช่ t ~ 10^17
    w0 = welch([9, 9, 9], [0.4, 0.4, 0.4])
    ok('constant groups → welch NaN (SD=0)', 1.0 if math.isnan(w0['p']) and w0['why'] else 0.0, 1.0, 0)
    ok('constant groups → Hedges g NaN', 1.0 if math.isnan(hedges_g([9, 9, 9], [0.4, 0.4, 0.4])) else 0.0, 1.0, 0)
    ok('var1 of [0.1]*3 = 0', var1([0.1, 0.1, 0.1]), 0.0, 0)
    # 8) ช่วงเชื่อมั่นของอัตราส่วน: สูตรมือ (math ล้วน) + กรณีคำนวณไม่ได้
    off, on = [10.0, 11.0, 9.5, 10.4, 10.1], [2.0, 2.5, 1.8, 2.2]
    m1, m2 = sum(off) / 5, sum(on) / 4
    v1 = sum((x - m1) ** 2 for x in off) / 4
    v2 = sum((x - m2) ** 2 for x in on) / 3
    u1, u2 = v1 / (5 * m1 * m1), v2 / (4 * m2 * m2)
    nu = (u1 + u2) ** 2 / (u1 * u1 / 4 + u2 * u2 / 3)
    lo_, hi_, _ = ratio_ci(off, on)
    ok('ratio_ci lo (hand formula)', lo_, m1 / m2 * math.exp(-t_ppf(0.975, nu) * math.sqrt(u1 + u2)), 1e-12)
    ok('ratio_ci hi (hand formula)', hi_, m1 / m2 * math.exp(t_ppf(0.975, nu) * math.sqrt(u1 + u2)), 1e-12)
    c1 = compare(off, on)
    ok('CI contains estimate', 1.0 if c1['pct_red_lo'] <= c1['pct_red'] <= c1['pct_red_hi'] and c1['ratio_lo'] <= c1['ratio'] <= c1['ratio_hi'] else 0.0, 1.0, 0)
    ok('pct CI = 100(1 − 1/R) at the ends', c1['pct_red_hi'], 100 * (1 - 1 / c1['ratio_hi']), 1e-12)
    ok('pct reduction', c1['pct_red'], (np.mean(off) - np.mean(on)) / np.mean(off) * 100, 1e-12)
    ok('ratio', c1['ratio'], np.mean(off) / np.mean(on), 1e-12)
    # 10) ลำดับการบวกแบบเว็บ (ซ้าย→ขวา): ชุดที่ np.mean กับ JS reduce ได้ต่างกันที่จุดปัดของ toFixed
    xs = [6.703, 9.28, 1.664, 6.407, 2.772, 0.377, 0.241, 3.796]
    js = 0.0
    for x in xs:
        js += x
    ok('lr_mean = JS reduce order', lr_mean(xs), js / len(xs), 0)
    ok('ON mean 0 → CI NaN', 1.0 if math.isnan(ratio_ci([20, 25, 30], [0.0, 0.0, 0.0])[0]) else 0.0, 1.0, 0)
    ok('n<2 → CI NaN', 1.0 if math.isnan(compare([1, 2], [3])['pct_red_lo']) else 0.0, 1.0, 0)
    ok('floor binds → no ratio CI', 1.0 if math.isnan(compare([5, 6, 7], [0.0, 0.05, 0.02], ratio_floor=0.1)['ratio_lo']) else 0.0, 1.0, 0)
    # 9) coverage จริงของช่วง 95% (จำลองค่าปกติที่รู้อัตราส่วนจริง, seed คงที่) ต้องอยู่ราว 0.90–0.99
    rs = np.random.RandomState(20261224)
    for n_ in (3, 5):
        hit = 0
        for _ in range(400):
            lo_, hi_, _w = ratio_ci(rs.normal(10, 2, n_), np.abs(rs.normal(3, 1, n_)))
            hit += bool(lo_ <= 10 / 3 <= hi_)
        cov = hit / 400.0
        ok('coverage n=%d (≈0.95)' % n_, cov, 0.95, 0.05)
    bad = [c for c in checks if not c[3]]
    if verbose:
        print('stats self-test: %d/%d ผ่าน' % (len(checks) - len(bad), len(checks)))
    assert not bad, 'stats self-test FAILED: %s' % [c[0] for c in bad]
    return len(checks)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    selftest()
