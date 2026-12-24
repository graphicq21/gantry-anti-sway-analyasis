# -*- coding: utf-8 -*-
"""metrics.py — คำนวณค่าผลใหม่จาก "กราฟรายรอบ (telemetry)" ของแต่ละรอบ เทียบกับตัวเลขที่บอร์ดสรุปมา + เช็กกับฟิสิกส์ (ไม่ใช้ scipy)

ทำไมต้องมี: ตัวเลขในตารางผล (θmax, เวลานิ่ง, หยุดแกว่งที่, ...) บอร์ดคำนวณเองระหว่างทดลองทุก 2 ms
ไฟล์กราฟรายรอบคือ telemetry ~50 จุด/วินาที "ของบอร์ดเอง" (θ/ω จาก observer, x/v/a = ค่าที่สั่ง · ไม่มีค่าไจโรดิบ)
ถ้าคิดค่าในตารางใหม่จากจุดเหล่านี้ด้วยนิยามเดียวกับเฟิร์มแวร์แล้ว "ค่าของบอร์ดตกอยู่ในช่วงที่คำนวณได้"
= ตัวเลขสรุปของบอร์ดสอดคล้องกับข้อมูลรายจุดของบอร์ดเอง (จับบั๊กการสรุป/การส่ง/การปัดเลข/การแก้แบบไม่ระวังได้)
**ไม่ใช่** การวัดซ้ำด้วยเซนเซอร์อิสระ และไม่ได้พิสูจน์ความแม่นของมุม (ดูส่วนฟิสิกส์ + kick_scale_fit ข้างล่าง)

ที่มา: แกนหลักของไฟล์นี้ (ตั้งแต่ "core" ถึง "self-test") ยกมาจากโค้ดอ้างอิงรุ่นแก้แล้วของงานวิจัยข้อมูล
(research_recompute_verified, trace_metrics_ref_v5.py md5 9ec1c417…) แบบคำต่อคำ ยกเว้นที่บอกไว้ข้างล่าง
  * ขอบเขตการทดสอบ (บอกตรง ๆ): โค้ดอ้างอิงผ่านการทดสอบของงานวิจัยกับตัวจำลองเฟิร์มแวร์แบบ "ปิดระบบ (OFF)" เท่านั้น
    (2,400 รอบ ~99,000 การเช็ก — สคริปต์ชุดนั้นไม่ได้อยู่ใน repo) · ใน repo มีชุดทดสอบตัวเอง 11 กรณีแบบ OFF
    (python analysis/metrics.py) · ฝั่งเปิดระบบ (ON) ไม่มีตัวจำลอง: ช่วงของ ON มาจากการอ่านโค้ดเฟิร์มแวร์
    + ตรวจกับกราฟ ON จริง 1 รอบระหว่างพัฒนา (ไฟล์นั้นไม่มีแถวผลคู่กัน จึงไม่ได้อยู่ใน repo)
สิ่งที่ต่างจากโค้ดอ้างอิง (บอกไว้ตรงนี้ให้ตรวจได้):
  * physics(): ζ ใช้ ωd = 2π/T0 (คาบที่แก้ผลมุมใหญ่แล้ว) แทน 2π/T (คาบดิบ) → ไม่เอียงสูงตอนแกว่งกว้าง (เหมือน L_eff ที่ใช้ T0)
  * recompute(): กราฟที่เริ่มกลางรอบ (จุดแรก > 0.1 s = เปิด/รีโหลดหน้าเว็บระหว่างทดลอง) เพิ่มกฎจากโค้ดอ้างอิง (ซึ่งดูแลแค่จุดแรกหาย 1–4 จุด):
    damp → ระยะออกห่าง/ตำแหน่งคลาด = เช็กไม่ได้ (ไม่รู้ x0) และแกว่งสูงสุดหลังเริ่มเช็กแค่ขอบล่าง ·
    ไป-กลับที่กราฟเริ่มหลังจอดครั้งสุดท้าย → แกว่งหลังจอดเช็กแค่ขอบล่าง และ tick สุดท้ายที่ยังไม่นิ่งอาจอยู่ก่อนจุดแรก ·
    หยุดแกว่งที่ (ไม่เห็นค่าเกิน thr ในกราฟ) → อยู่ใน [0, จุดแรก]
  * recompute(): ไม่รู้ปลายราง A/B (ไม่มีคำสั่งในไฟล์ JSON) → infer_ends เดาจากจุดจอด (แม่นเฉพาะ OFF) แล้วขยายช่วงระยะเลยปลาย
    ด้วยความคลาดของการเดา (ends_spread ≥ 0.05 mm) · check_run: ตำแหน่งคลาดตอนจบ และรอบ ON = เช็กไม่ได้เมื่อปลายรางเป็นค่าเดา
  * ส่วนท้ายไฟล์ (adapters) คือส่วนต่อกับตาราง runs ของ gantry_data.py + กฎความสอดคล้องภายในแถว + kick_scale_fit
    · max_accel ใช้แค่ "บอร์ด ≥ กราฟ" เป็นเกณฑ์ผ่าน (บอร์ดสูงกว่าขอบบน = หมายเหตุ) เพราะกราฟ 50 Hz เห็นแค่ 1 ใน 10 tick
    · กราฟที่มีหลายช่วง (t_s ย้อนกลับ) ไม่เทียบ

นิยามที่ใช้ (Code_16 Bord_1_Contoll.ino = Test_14, protocol v12 · โค้ดเก็บผลเหมือนเดิมตั้งแต่ v7):
  profile_s = เวลาจอดครั้งสุดท้าย (state 4 → 5) · max_swing_moving/after = max|θ| ตอน state 4 / 5 ·
  settle_s = tick สุดท้ายที่ "ยังไม่นิ่ง" (amp ≥ thr หรือ |v| ≥ 5 mm/s) − profile_s · settle ประมาณ = ฟิต exp 2 จุด ·
  still_at_s = tick สุดท้ายที่ amp ≥ thr · overshoot = max(x − B, A − x) (damp: max|x − x0|) · max_accel = max|a สั่ง| ·
  final_err = x − เป้า (เป้า = ปลายเที่ยวสุดท้าย · ถ้าหยุดก่อนจอดครั้งสุดท้าย เป้ายังเป็น A) · ทศนิยมตามที่บอร์ดพิมพ์ (ROUND)
ฟิสิกส์ (ช่วงรถจอดนิ่ง = ลูกตุ้มแกว่งอิสระ): คาบจากจุดตัดศูนย์ของ θ และ ω → แก้มุมใหญ่ T0 = T·AGM(1, cos(A/2)) →
  L_eff = g(T0/2π)² · ความหน่วงจากฟิต ln(amp) (numpy.polyfit) → λ, τ, ζ, Q, log decrement + ตรวจด้วยยอดคลื่นทุกครึ่งคาบ ·
  ω0 ที่บอร์ดใช้ ถอดกลับจากสูตร amp · เปิดระบบ: อัตราลดแอมพลิจูดเทียบขีดจำกัด bang-bang (+ ความหน่วงเทียบเท่าเมื่อลดแบบ exponential)
  เช็กพวกนี้ยืนยัน "จังหวะ/คาบ/ความหน่วง" ได้ แต่ไม่ไวต่อสเกลหรือเครื่องหมายของมุม (คูณมุมทั้งรอบด้วย k แล้วคาบ/λ/ω0 เท่าเดิม)
  → kick_scale_fit(): ฟิตมุมที่บันทึกกับการตอบสนองของลูกตุ้มต่อการเร่งของรถที่สั่ง (รอบ OFF ไป-กลับ) ได้สเกล k
    (k ≈ 1 = ขนาดและเครื่องหมายของมุมสอดคล้องกับฟิสิกส์ · k < 0 = เครื่องหมายกลับ) — ข้อจำกัด: θ ในไฟล์มาจาก observer
    ที่ใช้โมเดลลูกตุ้มคล้ายกันช่วยประมาณ จึงไม่ใช่การสอบเทียบอิสระ (ควรสอบเทียบด้วยวิดีโอ/ไม้บรรทัดอีกครั้ง)

ทดสอบตัวเอง:  python analysis/metrics.py   (ตัวจำลองเฟิร์มแวร์ 500 Hz แบบ OFF → กราฟ 50 Hz → คำนวณซ้ำ → ต้องตรงทุกช่อง)
"""
import io
import math
import sys
import warnings

import numpy as np
import pandas as pd

# ================================================================== core (ยกมาจากโค้ดอ้างอิง research_recompute_verified v5)
G = 9.81               # :77   GRAV - the g the board uses for period <-> length (local g ~9.78 changes L by 0.3 %)
BOARD_DT = 0.002       # :73   CTRL_HZ 500
TELEM_DT = 0.020       # :74   TELEM_DIV 10 -> 50 Hz
SETTLE_V_MMS = 5.0     # :97   cart must be slower than this to count as still
EST_START_S = 1.0      # :98   decay estimate uses amp 1 s after the last park
SWING_GO_DEG = 1.5     # :1132 SH_SWING_GO_DEG -> RUN_OPT_SWUNG
COM_GUESS_MM = 5.0     # :500  first-guess CoM offset (auto-ID, before the set is measured)
WIRE_K = 0.05          # :499  wire stiffness of the first-guess formula
KPOS_OPEN = 5.0        # :86
COLS = ['t_s', 'x_mm', 'v_mms', 'theta_deg', 'omega_dps', 'amp_deg', 'a_mms2', 'state', 'leg', 'parked',
        'to_a', 'theta_y_deg', 'amp_y_deg']
D2R = math.pi / 180.0
NAN = float('nan')
R_AMP = 0.0005         # amp/theta printed with 3 decimals (Bord_2_WebServer.ino:651, web/index.html:1118)
R_V = 0.05             # v printed with 1 decimal
# Board result print rounding (Bord_2_WebServer.ino:875 JSON, :909 CSV): half of the last printed digit
ROUND = {'profile_s': 5e-4, 'max_swing_moving_deg': 5e-4, 'max_swing_after_deg': 5e-4, 'settle_s': 5e-4, 'total_s': 5e-4,
         'start_amp_deg': 5e-3, 'still_at_s': 5e-3, 'final_err_mm': 5e-3, 'overshoot_mm': 5e-3, 'thr_deg': 5e-3,
         'max_accel_mms2': 0.5, 'vmax_mms': 0.05, 'amax_mms2': 0.5, 'dist_mm': 0.05}
# UNCONFIRMED bound on the cart speed at the launch tick of a run started from the swing pump (launchPending,
# Bord_1_Contoll.ino:1429-1436; Test_14+ keeps it, <= Test_13 dropped it to 0 in one tick). Sample trace fits ~1.6 mm/s.
V0_MAX = 3.0
PARTIAL_S = 0.1        # ส่วนต่อเพิ่ม: จุดแรกของกราฟ > 0.1 s = กราฟเริ่มกลางรอบ (เปิด/รีโหลดหน้าเว็บระหว่างทดลอง)
END_NAMES = ['ok', 'timeout', 'user_stop', 'soft_limit', 'sensor', 'not_still', 'limit_switch']
SET_NAMES = ['none', 'measured', 'estimated']


def fin(v):
    return v is not None and isinstance(v, (int, float, np.floating, np.integer)) and np.isfinite(v)



def _load_trace_ref(src):
    """Read a trace CSV (path or file-like, UTF-8 with BOM). Keeps states 4/5, sorted by t_s."""
    df = pd.read_csv(src, encoding='utf-8-sig')
    df.columns = [str(c).strip() for c in df.columns]
    miss = [c for c in COLS[:8] if c not in df.columns]
    if miss:
        raise ValueError('not a gantry trace CSV, missing columns: %s' % miss)
    for c in COLS:                      # older exports (v6/v7) lack to_a / theta_y / amp_y
        if c not in df.columns:
            df[c] = np.nan
    df = df[COLS].apply(pd.to_numeric, errors='coerce').dropna(subset=['t_s'])
    df = df.sort_values('t_s', kind='mergesort').drop_duplicates('t_s', keep='first')
    return df[df['state'].isin([4, 5])].reset_index(drop=True)


def amp_energy_deg(theta_deg, omega_dps, w0):
    """Board formula (Bord_1_Contoll.ino:1875-1876)."""
    hs = np.sin(np.asarray(theta_deg, float) * D2R / 2)
    hv = np.asarray(omega_dps, float) * D2R / (2 * w0)
    return 2 * np.arcsin(np.sqrt(np.minimum(hs * hs + hv * hv, 0.9999))) / D2R


def agm(a, b, n=12):
    a = np.asarray(a, float).copy(); b = np.asarray(b, float).copy()
    for _ in range(n):
        a, b = (a + b) / 2, np.sqrt(a * b)
    return a


def between_max(t, y):
    """Upper bound of y between consecutive samples (len n-1): max of the endpoints, a smooth-peak bound
    (|2nd difference|/4) and a corner bound (lines extended from the neighbouring intervals meet inside the interval,
    e.g. the amplitude kink when the cart parks and its acceleration jumps to 0)."""
    t = np.asarray(t, float); y = np.asarray(y, float); n = len(y)
    if n < 2:
        return np.zeros(0)
    U = np.maximum(y[:-1], y[1:])
    if n >= 3:
        d2 = np.zeros(n); d2[1:-1] = np.abs(y[2:] - 2 * y[1:-1] + y[:-2])
        U = U + np.maximum(d2[:-1], d2[1:]) / 4
        s = np.diff(y) / np.maximum(np.diff(t), 1e-9)            # slope of each interval
        for k in range(1, n - 2):                                 # interval k has neighbours k-1 and k+1
            s1, s2 = s[k - 1], s[k + 1]
            if s1 != s2:
                tc = (y[k + 1] - y[k] + s1 * t[k] - s2 * t[k + 1]) / (s1 - s2)
                if t[k] < tc < t[k + 1]:
                    U[k] = max(U[k], y[k] + s1 * (tc - t[k]))
    return U


def last_exceed_interval(t, series):
    """Board's LAST tick on which any (y >= thr) held, from 50 Hz samples. series = [(y, thr, print_rounding)].
    lo = last sample where it surely held; hi = end of the last sample interval where it MAY have held
    (print rounding + between_max). Returns (lo, hi, n_maybe_only) or None when it never possibly held."""
    n = len(t)
    strict = np.zeros(n, bool); maybe = np.zeros(n, bool)       # maybe[k]: some tick in [t_k, t_k+1) may satisfy it
    for y, thr, r in series:
        y = np.asarray(y, float)
        strict |= y >= thr + r
        m = y >= thr - r
        if n >= 2:
            m[:-1] |= between_max(t, y) + r >= thr
        maybe |= m
    im = np.flatnonzero(maybe)
    if len(im) == 0:
        return None
    k = im[-1]
    hi = (t[k + 1] if k + 1 < n else t[k] + TELEM_DT) - BOARD_DT
    isr = np.flatnonzero(strict)
    lo = t[isr[-1]] if len(isr) else t[0] - TELEM_DT
    return (float(lo), float(max(hi, lo)), int(np.sum(maybe & ~strict)))


def parabolic_peak(t, y, i):
    """Vertex of the parabola through samples i-1, i, i+1 (sub-sample peak of a smooth signal)."""
    if i <= 0 or i >= len(y) - 1 or t[i + 1] - t[i] > 1.5 * TELEM_DT or t[i] - t[i - 1] > 1.5 * TELEM_DT:
        return float(t[i]), float(y[i])
    y0, y1, y2 = y[i - 1], y[i], y[i + 1]
    den = y0 - 2 * y1 + y2
    if den == 0:
        return float(t[i]), float(y1)
    d = 0.5 * (y0 - y2) / den
    if abs(d) > 1:
        return float(t[i]), float(y1)
    return float(t[i] + d * (t[i + 1] - t[i])), float(y1 - 0.25 * (y0 - y2) * d)


def sampling_report(df):
    t = df['t_s'].to_numpy(); st = df['state'].to_numpy()
    dt = np.diff(t) if len(t) > 1 else np.array([TELEM_DT])
    gaps = dt > 1.5 * TELEM_DT
    return dict(n=int(len(t)), t_first=float(t[0]), t_last=float(t[-1]), dt_median=float(np.median(dt)),
                n_gaps=int(gaps.sum()), max_gap_s=float(dt.max()), lost_samples=int(np.round(dt[gaps] / TELEM_DT - 1).sum()),
                coverage=float(len(t) * TELEM_DT / (t[-1] - t[0] + TELEM_DT)), starts_at_run_start=bool(t[0] < TELEM_DT + 0.001),
                n_state4=int((st == 4).sum()), n_state5=int((st == 5).sum()),
                state_order_ok=bool(not np.any((st[:-1] == 5) & (st[1:] == 4))) if len(st) > 1 else True,
                max_leg=int(np.nanmax(df['leg'].to_numpy())) if df['leg'].notna().any() else 0)


# =========================================================================================== physics core
def w0_from_amp(df, min_amp=0.3):
    """Board's model frequency w0 (= wnNow) back-solved from the amp identity
    sin^2(A/2) - sin^2(th/2) = (om/(2 w0))^2, using samples near the vertical (omega term dominant)."""
    th = df['theta_deg'].to_numpy(float); om = df['omega_dps'].to_numpy(float); A = df['amp_deg'].to_numpy(float)
    sA = np.sin(A * D2R / 2) ** 2
    s2 = sA - np.sin(th * D2R / 2) ** 2
    with np.errstate(divide='ignore', invalid='ignore'):
        frac = np.where(sA > 0, s2 / sA, 0)
        m = (A >= min_amp) & (frac > 0.5) & (np.abs(om) > 1.0) & (s2 > 0)
        w = np.abs(om[m]) * D2R / (2 * np.sqrt(s2[m]))
    out = dict(n=int(m.sum()), w0=NAN, T0_s=NAN, Lf_mm=NAN, iqr_rel=NAN, resid_rms_deg=NAN, resid_max_deg=NAN)
    if m.sum() >= 3:
        w0 = float(np.median(w))
        r = A - amp_energy_deg(th, om, w0)
        out.update(w0=w0, T0_s=2 * math.pi / w0, Lf_mm=G / w0 ** 2 * 1000,
                   iqr_rel=float((np.percentile(w, 75) - np.percentile(w, 25)) / w0),
                   resid_rms_deg=float(np.sqrt(np.mean(r ** 2))), resid_max_deg=float(np.max(np.abs(r))))
    return out


def still_cart_segments(df, v_tol=0.5, a_tol=60.0, min_len_s=2.0, max_gap_s=0.1):
    """Index ranges where the cart is parked (|v| <= v_tol mm/s and |a| <= a_tol mm/s^2) = free pendulum."""
    t = df['t_s'].to_numpy()
    m = (np.abs(df['v_mms'].to_numpy()) <= v_tol) & (np.abs(df['a_mms2'].to_numpy()) <= a_tol)
    segs, i0 = [], None
    for i in range(len(t) + 1):
        end = i == len(t) or not m[i] or (i > 0 and t[i] - t[i - 1] > max_gap_s)
        if i0 is not None and end:
            if t[i - 1] - t[i0] >= min_len_s: segs.append((i0, i - 1))
            i0 = None
        if i < len(t) and m[i] and i0 is None:
            i0 = i
    return segs


def crossings(t, y, amp, min_amp=0.3, max_dt=0.05):
    """Interpolated zero crossings of y -> (times, +1 up / -1 down); alternation enforced, chatter (<0.1 s) removed."""
    tc, ty = [], []
    for i in range(len(y) - 1):
        if t[i + 1] - t[i] > max_dt or min(amp[i], amp[i + 1]) < min_amp:
            continue
        up = y[i] < 0 <= y[i + 1]; dn = y[i] > 0 >= y[i + 1]
        if up or dn:
            tc.append(t[i] - y[i] * (t[i + 1] - t[i]) / (y[i + 1] - y[i])); ty.append(1 if up else -1)
    kt, ky = [], []
    for c, s in zip(tc, ty):
        if kt and (s == ky[-1] or c - kt[-1] < 0.1):
            if s != ky[-1]:
                kt.pop(); ky.pop()
            continue
        kt.append(c); ky.append(s)
    return np.array(kt), np.array(ky)


def period_from_segment(t, th, om, amp, min_amp=0.3):
    """Full periods between same-direction zero crossings of theta and of omega (offset-robust) and the
    exact large-angle correction T0 = T * AGM(1, cos(A/2))  (T = T0 / AGM for a rigid pendulum)."""
    per, amps = [], []
    for y in (th, om):
        tc, ty = crossings(t, y, amp, min_amp)
        for s in (1, -1):
            c = tc[ty == s]
            for k in range(len(c) - 1):
                mm = (t >= c[k]) & (t <= c[k + 1])
                per.append(c[k + 1] - c[k]); amps.append(np.mean(amp[mm]) if mm.any() else NAN)
    per = np.array(per); amps = np.array(amps)
    if len(per) < 2:
        return dict(n=int(len(per)), T_s=NAN, T_sd=NAN, T0_s=NAN, A_mean_deg=NAN)
    ok = np.abs(per / np.median(per) - 1) < 0.25                  # drop periods spanning a missed crossing
    per, amps = per[ok], amps[ok]
    T0 = per * agm(1.0, np.cos(np.nan_to_num(amps) * D2R / 2))
    return dict(n=int(len(per)), T_s=float(np.mean(per)), T_sd=float(np.std(per, ddof=1)) if len(per) > 1 else NAN,
                T0_s=float(np.mean(T0)), A_mean_deg=float(np.nanmean(amps)))


def half_cycle_peaks(t, th, amp, min_amp=0.3):
    """|theta| maxima between consecutive zero crossings, parabola-refined (one per half cycle)."""
    tc, _ = crossings(t, th, amp, min_amp)
    pk_t, pk_a = [], []
    for c0, c1 in zip(tc[:-1], tc[1:]):
        idx = np.flatnonzero((t > c0) & (t < c1))
        if len(idx) < 3: continue
        i = idx[np.argmax(np.abs(th[idx]))]
        tp, ap = parabolic_peak(t, np.abs(th), i)
        pk_t.append(tp); pk_a.append(ap)
    return np.array(pk_t), np.array(pk_a)


def decay_fit(t, A, floor=0.2):
    """A = A0 exp(-lam t) by least squares on ln A (numpy.polyfit), with a Coulomb (linear) alternative and
    early/late lambda to expose amplitude-dependent damping."""
    m = (A >= floor) & np.isfinite(A)
    t, A = t[m], A[m]
    out = dict(n=int(len(t)), lam=NAN, tau_s=NAN, r2_log=NAN, rms_log=NAN, lam_early=NAN, lam_late=NAN,
               coulomb_deg_per_s=NAN, r2_lin_exp=NAN, r2_lin_coulomb=NAN, A_start=NAN, A_end=NAN, t_start=NAN, lnA0=NAN)
    if len(t) < 5 or t[-1] - t[0] < 1.0:
        return out
    y = np.log(A); p = np.polyfit(t, y, 1); r = y - np.polyval(p, t)
    lam = -p[0]; ss = np.sum((y - y.mean()) ** 2)
    q = np.polyfit(t, A, 1); ssA = np.sum((A - A.mean()) ** 2)
    h = len(t) // 2
    out.update(lam=float(lam), tau_s=float(1 / lam) if lam > 0 else NAN, r2_log=float(1 - np.sum(r ** 2) / ss) if ss > 0 else NAN,
               rms_log=float(np.sqrt(np.mean(r ** 2))),
               lam_early=float(-np.polyfit(t[:h], y[:h], 1)[0]) if h >= 3 else NAN,
               lam_late=float(-np.polyfit(t[h:], y[h:], 1)[0]) if len(t) - h >= 3 else NAN,
               coulomb_deg_per_s=float(-q[0]),
               r2_lin_exp=float(1 - np.sum((A - np.exp(np.polyval(p, t))) ** 2) / ssA) if ssA > 0 else NAN,
               r2_lin_coulomb=float(1 - np.sum((A - np.polyval(q, t)) ** 2) / ssA) if ssA > 0 else NAN,
               A_start=float(A[0]), A_end=float(A[-1]), t_start=float(t[0]), lnA0=float(p[1]))
    return out


def kinematic_checks(df):
    """Internal consistency: x vs integral of v, dv/dt vs a, dtheta/dt vs omega (contiguous samples only)."""
    t = df['t_s'].to_numpy(float); x = df['x_mm'].to_numpy(float); v = df['v_mms'].to_numpy(float)
    a = df['a_mms2'].to_numpy(float); th = df['theta_deg'].to_numpy(float); om = df['omega_dps'].to_numpy(float)
    out = dict(x_vs_intv_rms_mm=NAN, x_vs_intv_max_mm=NAN, v_vs_a_median_abs=NAN, v_vs_a_p90_abs=NAN, th_vs_om_rel_rms=NAN)
    if len(t) < 4:
        return out
    dt = np.diff(t); g1 = dt < 1.5 * TELEM_DT
    rx = (np.diff(x) - 0.5 * (v[1:] + v[:-1]) * dt)[g1]
    if len(rx):
        out.update(x_vs_intv_rms_mm=float(np.sqrt(np.mean(rx ** 2))), x_vs_intv_max_mm=float(np.max(np.abs(rx))))
    d2 = t[2:] - t[:-2]; g2 = d2 < 3 * TELEM_DT
    if g2.any():
        rv = ((v[2:] - v[:-2]) / d2 - a[1:-1])[g2]
        out.update(v_vs_a_median_abs=float(np.median(np.abs(rv))), v_vs_a_p90_abs=float(np.percentile(np.abs(rv), 90)))
        rt = ((th[2:] - th[:-2]) / d2 - om[1:-1])[g2]; den = np.sqrt(np.mean(om[1:-1][g2] ** 2))
        out['th_vs_om_rel_rms'] = float(np.sqrt(np.mean(rt ** 2)) / den) if den > 0 else NAN
    return out


# =========================================================================================== metrics
def infer_ends(df):
    """Fallback rail ends (A, B) from parked samples + final park + start (exact for OFF runs only)."""
    st = df['state'].to_numpy(); x = df['x_mm'].to_numpy(float); pk = df['parked'].fillna(0).to_numpy() > 0
    cand = list(x[(st == 4) & pk])
    i5 = np.flatnonzero(st == 5)
    if len(i5): cand.append(x[i5[0]])
    if df['t_s'].iloc[0] < TELEM_DT + 0.001 and st[0] == 4 and df['amp_deg'].iloc[0] < SWING_GO_DEG: cand.append(x[0])
    if len(cand) < 2 or max(cand) - min(cand) < 50: return None
    c = np.array(cand); mid = 0.5 * (c.min() + c.max())
    return float(np.median(c[c < mid])), float(np.median(c[c >= mid]))


def ends_spread(df, ends):
    """ส่วนต่อเพิ่มจากโค้ดอ้างอิง: ความไม่แน่นอนของปลายราง A/B ที่ infer_ends เดาจากจุดจอด = ค่าผู้สมัครที่ห่างจากค่าที่เดามากสุดแต่ละฝั่ง
    แต่ไม่ต่ำกว่า 0.05 mm — รถ OFF จอดคลาดจากปลายจริงได้หลายสเต็ปตอนเทอมแก้ตำแหน่งยังไล่อยู่ (ฝั่งที่มีผู้สมัครตัวเดียวก็ยังไม่แน่นอน)"""
    st = df['state'].to_numpy(); x = df['x_mm'].to_numpy(float); pk = df['parked'].fillna(0).to_numpy() > 0
    cand = list(x[(st == 4) & pk])
    i5 = np.flatnonzero(st == 5)
    if len(i5): cand.append(x[i5[0]])
    if df['t_s'].iloc[0] < TELEM_DT + 0.001 and st[0] == 4 and df['amp_deg'].iloc[0] < SWING_GO_DEG: cand.append(x[0])
    c = np.array(cand); mid = 0.5 * (ends[0] + ends[1])
    lo_, hi_ = c[c < mid], c[c >= mid]
    uA = float(np.max(np.abs(lo_ - ends[0]))) if len(lo_) else 0.0
    uB = float(np.max(np.abs(hi_ - ends[1]))) if len(hi_) else 0.0
    return max(uA, 0.05), max(uB, 0.05)


def recompute(df, thr=None, hold=None, timeout=None, test=None, ends=None, end_reason=None, w0=None, T_known=None,
              lam_free=None, ripple=None, mode=None, spm=None, v0_max=V0_MAX, partial_s=PARTIAL_S):
    """Board result fields recomputed from the trace by the firmware definitions.
    R[field] = point estimate; R['iv'][field] = (lo, hi) interval that must contain the board's 500 Hz value.
    mode: 0 = OFF (open loop), 1 = ON, None = unknown (treated like OFF for the launch-spike allowance).
    A sample at t_s = 0 is the launch tick: the board's bookkeeping counts it only when the run was started straight from
    a web command (startRun/startDamp inside handleCmd); after RETURN / WAIT_STILL / the swing pump it does not
    (Bord_1_Contoll.ino:1900 vs :1987, :2012, :1536) -> it only widens upper bounds, never raises lower bounds.
    partial_s (ส่วนต่อเพิ่มจากโค้ดอ้างอิง): จุดแรกหลัง partial_s = กราฟเริ่มกลางรอบ → ช่องที่ต้องเห็นต้นรอบเช็กไม่ได้/เช็กแค่ขอบล่าง"""
    t = df['t_s'].to_numpy(float); st = df['state'].to_numpy(); x = df['x_mm'].to_numpy(float)
    v = df['v_mms'].to_numpy(float); th = df['theta_deg'].to_numpy(float); om = df['omega_dps'].to_numpy(float)
    A = df['amp_deg'].to_numpy(float); a = df['a_mms2'].to_numpy(float)
    i4 = np.flatnonzero(st == 4); i5 = np.flatnonzero(st == 5)
    test = test or ('damp' if len(i4) == 0 else 'shuttle')
    wq = w0 if fin(w0) else 2 * math.pi / 0.9
    R = dict(test=test, iv={}); iv = R['iv']
    pos = t > 0.0005                                             # samples after the launch tick (see docstring)
    kick0 = wq * v0_max / 1000.0 / G / D2R                       # amplitude change from an unknown launch speed v0 (deg)
    tL = t[-1]; t_end_max = tL + TELEM_DT                       # run ended after the last in-run sample, at most 20 ms later
    # ---- profile_s = moveEndT (:1193 / :1672); damp: 0 (:1561)
    if test == 'damp':
        Tlo = Thi = 0.0
    elif len(i5) == 0:                                          # stopped while moving: mv = t at stop
        Tlo, Thi = tL + BOARD_DT, t_end_max
    else:
        Tlo, Thi = (t[i4[-1]] + BOARD_DT if len(i4) else 0.0), t[i5[0]]
    iv['profile_s'] = (Tlo, Thi)
    R['profile_s'] = 0.5 * (Tlo + Thi)
    T = float(T_known) if fin(T_known) else R['profile_s']
    TB = (T, T) if fin(T_known) else (Tlo, Thi)
    # ---- start amplitude a0 = ampDeg when the profile starts, before the cart moved (:1564, :1658)
    corr = NAN
    if fin(w0):                                                  # undo the pivot kick dv of the first 0-18 ms: th' += dv/L, L = g/w0^2
        corr = float(amp_energy_deg(th[0], om[0] + (v[0] / 1000.0) * w0 * w0 / G / D2R, w0))
    kick = abs(wq * v[0] / 1000.0 / G) / D2R                     # size of the phasor shift caused by dv (deg)
    disp = 0.5 * abs(a[0]) / 1000.0 * wq * wq / G * t[0] ** 2 / D2R   # lean built up during the first t[0] s (deg)
    j = min(2, len(t) - 1)
    if np.max(np.abs(v[:j + 1])) < 0.5:                          # cart still: natural decay + 2w ripple during the first t[0] s
        nat = 2 * abs(A[j] - A[0]) / max(t[j] - t[0], TELEM_DT) * t[0]      # (instantaneous rate <= 2x mean rate)
        if fin(lam_free):                                        # decay rate known from the free segment (+ w0 mismatch ripple)
            nat = max(nat, 2.2 * lam_free * t[0] * A[0] + 2 * (ripple if fin(ripple) else 0.03) * A[0] * wq * t[0])
        else:
            nat = max(nat, 0.7 * t[0] * A[0])                    # passive pendulum: lam <= 0.35 1/s, x2 at the vertical
        lo, hi = A[0] - 0.02 - nat - kick0, A[0] + 0.02 + nat + kick0   # kick0: cart may have been stopped from v0 at t~0
    else:                                                        # cart moving: kick model +-25 %, ripple (w0 off <= 3 %), decay
        rip = 0.06 * A[0] * wq * t[0]
        lo = min(A[0], corr if fin(corr) else A[0]) - 0.02 - 0.25 * kick - rip - disp - (0 if fin(corr) else kick)
        hi = max(A[0], corr if fin(corr) else A[0]) + 0.02 + 0.25 * kick + rip + disp + 0.6 * t[0] * A[0] + (0 if fin(corr) else kick)
        lo -= kick0; hi += kick0                                 # the kick model assumes v = 0 at t = 0; launchPending may start at v0
    R['start_amp_first_sample'] = float(A[0]); R['start_amp_corrected'] = corr
    R['start_amp_deg'] = corr if fin(corr) else float(A[0])
    if t[0] < 0.0005:                                            # launch-tick sample: ampDeg is the very value stored as a0 (:1564/:1658)
        lo, hi = A[0] - R_AMP - 1e-4, A[0] + R_AMP + 1e-4; R['start_amp_deg'] = float(A[0])
    iv['start_amp_deg'] = (lo, hi)
    R['swung_start'] = bool(R['start_amp_deg'] >= SWING_GO_DEG) if test != 'damp' else None
    R['trace_starts_late'] = bool(t[0] >= TELEM_DT + 0.001)
    R['unverifiable'] = []                                       # fields the trace cannot check (compare() -> ok = None)
    # end of run <= 20 ms after the last sample: quiet for ok/timeout (cart parked or creeping), anything for early stops
    early = (end_reason not in (None, 'ok', 'timeout', 'ok?')) or (test != 'damp' and len(i5) == 0)
    a_end = float(np.max(np.abs(a))) if early else min(float(np.max(np.abs(a))), 2.0 * float(np.max(np.abs(a[-3:]))) + 25.0)

    # ---- max |theta| while moving / after the last park (:2060-2062); damp: "moving" field = a0 (:1563)
    def peak(idx, seg0, seg1):
        if len(idx) == 0:
            return NAN, NAN, (0.0, 0.0)
        k = idx[np.argmax(np.abs(th[idx]))]
        raw = float(abs(th[k])); _, ref = parabolic_peak(t, np.abs(th), k)
        ip = idx[pos[idx]]
        raw_lo = float(np.max(np.abs(th[ip]))) if len(ip) else 0.0   # a t = 0 sample may be outside the board's bookkeeping
        sp = max([TELEM_DT] + [abs(t[j] - t[k]) for j in (k - 1, k + 1) if 0 <= j < len(t)])
        top = max(raw, ref) / math.cos(min(math.pi * wq / (2 * math.pi) * sp, 1.2))
        if len(idx) >= 3:                                       # between-sample bound (handles an off-centre swing about the lean)
            top = max(top, float(np.max(between_max(t[idx], np.abs(th[idx])))))
        # the true maximum may sit between a segment edge (run start / last park / run end) and the nearest sample:
        # bound |theta| there by Taylor: |th| + |om| de + 0.5 (w0^2 |th| + cart-accel term) de^2
        for kk, de in ((idx[0], t[idx[0]] - seg0), (idx[-1], seg1 - t[idx[-1]])):
            if de > 0:
                acc_t = wq * wq * abs(th[kk]) + abs(a[kk]) / 1000.0 * wq * wq / G / D2R
                top = max(top, abs(th[kk]) + abs(om[kk]) * de + 0.5 * acc_t * de * de)
        return raw, max(raw, ref), (raw_lo - R_AMP - 1e-4, top + 0.002)
    if test == 'damp':
        R['max_swing_moving_deg'] = R['start_amp_deg']; iv['max_swing_moving_deg'] = iv['start_amp_deg']
        raw, ref, ivv = peak(np.arange(len(t)), 0.0, t_end_max)
    else:
        raw, ref, iv['max_swing_moving_deg'] = peak(i4, 0.0, Thi)
        R['max_swing_moving_deg'] = ref; R['max_swing_moving_raw'] = raw
        raw, ref, ivv = peak(i5, Tlo, t_end_max)
    R['max_swing_after_deg'] = ref; R['max_swing_after_raw'] = raw; iv['max_swing_after_deg'] = ivv

    # ---- overshoot (:2064-2065) and final error (:1682)
    amax_seen = float(np.max(np.abs(a)))
    pad = 0.5 * amax_seen * (TELEM_DT / 2) ** 2 + 0.006          # extreme of x falls between samples where v = 0
    x0_unc = 0.0
    if test == 'damp':
        x0 = x[0] - 0.5 * v[0] * t[0]                            # x at t = 0 (release with v ~ 0)
        x0_unc = 0.5 * abs(v[0]) * t[0] + v0_max * t[0] + 0.006   # + launch speed v0 (launchPending) during the first t[0] s
        ov = float(np.max(np.abs(x - x0)))
        R.update(target_mm=float(x0), overshoot_mm=ov, ends=None, ends_source='start position (damp)')
        ov_end = abs(x[-1] - x0) + abs(v[-1]) * TELEM_DT + 0.5 * a_end * TELEM_DT ** 2   # up to 20 ms after the last sample
        iv['overshoot_mm'] = (ov - x0_unc - 0.006, max(ov + pad, ov_end + 0.006) + x0_unc)
    else:
        src = 'given'
        uA = uB = 0.0
        if ends is None:
            ends = infer_ends(df); src = 'inferred from parked samples (exact for OFF only)'
            if ends:                                             # ส่วนต่อเพิ่ม: เผื่อความคลาดของปลายรางที่เดาเอง
                uA, uB = ends_spread(df, ends)
        R['ends'] = ends; R['ends_source'] = src if ends else 'unknown'; R['ends_unc'] = (uA, uB)
        if ends:
            Ae, Be = ends
            ov = float(max(0.0, np.max(x - Be), np.max(Ae - x)))
            if len(i5):                                          # last park reached: runTarget = end of the last leg (:1194)
                xe = x[i5[0]]; tgt = Ae if abs(xe - Ae) < abs(xe - Be) else Be
            else:                                                # stopped before the last park: runTarget is still A (:1619)
                tgt = Ae
            R.update(overshoot_mm=ov, target_mm=float(tgt), dist_mm=float(Be - Ae), target_rule='last-leg end' if len(i5) else 'A (stopped before last park)')
            ov_end = max(x[-1] - Be, Ae - x[-1]) + abs(v[-1]) * TELEM_DT + 0.5 * a_end * TELEM_DT ** 2
            ue = max(uA, uB)
            iv['overshoot_mm'] = (max(0.0, ov - 0.006 - ue), max(ov + pad, ov_end + 0.006) + ue)
            x0_unc = uA if tgt == Ae else uB                     # ความคลาดของเป้าที่เดาเอง (0 ถ้ารู้ A/B จากคำสั่ง)
        else:
            R.update(overshoot_mm=NAN, target_mm=NAN)
    if fin(R['target_mm']):
        R['final_err_mm'] = float(x[-1] - R['target_mm'])
        u = 0.02 + abs(v[-1]) * TELEM_DT + x0_unc
        iv['final_err_mm'] = (R['final_err_mm'] - u, R['final_err_mm'] + u)
    else:
        R['final_err_mm'] = NAN
    # ---- max |aCmd| (:2066): trace holds every 10th tick -> board >= trace
    a_lo = float(np.max(np.abs(a[pos]))) if pos.any() else 0.0  # a t = 0 sample may be outside the bookkeeping
    hi_a = amax_seen + max(25.0, 0.04 * amax_seen)
    if fin(spm) and spm > 0:                                     # KPOS step-quantisation spikes: 1 step = KPOS/(spm*DT) mm/s^2
        hi_a = max(hi_a, amax_seen + 2.5 * KPOS_OPEN / (spm * BOARD_DT))
    R['max_accel_launch_spike_possible'] = False
    if mode != 1:                                                # OFF control has no vTrack: a carried-over v0 is removed in ONE tick
        swung = iv['start_amp_deg'][1] >= SWING_GO_DEG
        if test == 'damp' or swung:                              # runs that can start straight from the swing pump (launchPending)
            hi_a = max(hi_a, (amax_seen if test != 'damp' else 0.0) + v0_max / BOARD_DT + 25.0)
            R['max_accel_launch_spike_possible'] = True
    R['max_accel_mms2'] = amax_seen; iv['max_accel_mms2'] = (a_lo - 0.6, hi_a)
    if R['trace_starts_late']:                                   # first sample(s) lost: the start of the run is not in the trace
        R['unverifiable'] += ['start_amp_deg'] + (['max_swing_moving_deg'] if test == 'damp' else [])
        for f in ('max_swing_moving_deg', 'overshoot_mm', 'max_accel_mms2'):
            if f in iv: iv[f] = (iv[f][0], float('inf'))         # lower bounds stay valid, upper bounds do not
    # ---- ส่วนต่อเพิ่ม (ไม่มีในโค้ดอ้างอิง): กราฟเริ่มกลางรอบ = เปิด/รีโหลดหน้าเว็บระหว่างทดลอง (จุดแรก > partial_s)
    R['trace_partial'] = bool(t[0] > partial_s)
    R['trace_starts_after_park'] = bool(test != 'damp' and len(i4) == 0 and len(i5) > 0 and R['trace_starts_late'])
    if R['trace_partial'] and test == 'damp':
        # ไม่รู้ x0 (รถอาจขยับไปแล้วก่อนจุดแรก) → ระยะออกห่าง/ตำแหน่งคลาด เช็กไม่ได้
        R['unverifiable'] += [f for f in ('overshoot_mm', 'final_err_mm') if f not in R['unverifiable']]
    if (R['trace_partial'] and test == 'damp') or R['trace_starts_after_park']:
        # แกว่งสูงสุดของช่วงนั้นอาจเกิดก่อนจุดแรกของกราฟ → เช็กแค่ขอบล่าง
        iv['max_swing_after_deg'] = (iv['max_swing_after_deg'][0], float('inf'))
    vmx = float(np.max(np.abs(v))); sat = vmx > 1.0 and int(np.sum(np.abs(v) >= vmx - R_V)) >= 3
    R['max_speed_mms'] = vmx; R['speed_saturated'] = sat
    if test == 'damp':                                          # damp: result 'v' = vCap, 'a' = a_limit (:1592)
        iv['vmax_mms'] = (vmx - 0.06, vmx + 0.06 if sat else float('inf'))
    if len(i4):
        aa = np.abs(a[i4]); big = aa > 0.5 * aa.max() if aa.max() > 0 else aa > 0
        R['accel_plateau_mms2'] = float(np.median(aa[big])) if big.any() else NAN
        R['v_peak_moving_mms'] = float(np.max(np.abs(v[i4]))); R['x_range_moving_mm'] = float(x[i4].max() - x[i4].min())
        R['legs_seen'] = int(np.nanmax(df['leg'].to_numpy()[i4])) if df['leg'].notna().any() else 0

    # ---- settle / end / still_at / estimate: need thr (:2059, :2067-2073, :1688-1701)
    R.update(settle_s=NAN, settle_type=None, total_s=NAN, still_at_s=NAN, end_reason_inferred=None, est=None)
    if thr is None:
        return R
    S = np.arange(len(t)) if test == 'damp' else i5
    if len(S):
        ts, As, vs = t[S], A[S], np.abs(v[S])
        lbx = last_exceed_interval(ts, [(As, thr, R_AMP), (vs, SETTLE_V_MMS, R_V)])
        if lbx is None:                                         # never bad after the park -> mLastBad = last moving tick
            lb = (TB[0] - BOARD_DT, TB[1] - BOARD_DT)
            if test == 'damp':                                  # damp starts bad (a0 >= 2 thr, :1552): last bad tick before t[0]
                lb = (0.0, max(0.0, t[0] - BOARD_DT))
            if test != 'damp' and len(i4) and len(i5):          # ...unless the ticks between the park and the first settle
                ii = np.r_[i4[-2:], i5[:2]]; kgap = len(i4[-2:]) - 1   #    sample were bad (bound from the neighbours)
                for y, thr_, r in ((A, thr, R_AMP), (np.abs(v), SETTLE_V_MMS, R_V)):
                    if between_max(t[ii], y[ii])[kgap] + r >= thr_:
                        lb = (TB[0] - BOARD_DT, max(TB[1] - BOARD_DT, ts[0] - BOARD_DT))
            if R['trace_starts_after_park']:                    # ส่วนต่อเพิ่ม: กราฟเริ่มหลังจอด → tick ที่ไม่นิ่งอาจอยู่ก่อนจุดแรก
                lb = (TB[0] - BOARD_DT, max(TB[1] - BOARD_DT, ts[0] - BOARD_DT))
        else:
            lb = lbx[:2]
            if len(i5) and test != 'damp' and lb[0] < ts[0]:     # bad may end right at the park: lower end = last moving tick
                lb = (TB[0] - BOARD_DT, lb[1])
        R['last_bad_interval'] = lb
        # END_OK happens at the first tick with t - mLastBad >= hold, and after the last in-run sample
        ok_cons = None
        if hold is not None:
            e_lo, e_hi = tL - hold - BOARD_DT, t_end_max - hold
            ok_cons = bool(max(lb[0], e_lo) <= min(lb[1], e_hi) + 1e-9)
            if ok_cons and end_reason in (None, 'ok'):
                lb = (max(lb[0], e_lo), min(lb[1], e_hi))
        to_cons = bool(abs((T + timeout) - (tL + 0.5 * TELEM_DT)) <= 0.5 * TELEM_DT + 0.012) if timeout is not None else None
        R['end_consistent_with_ok'] = ok_cons; R['end_consistent_with_timeout'] = to_cons
        if hold is None and As[-1] < thr and vs[-1] < SETTLE_V_MMS:
            R['hold_s_inferred'] = (tL - lb[1], t_end_max - lb[0])
        R['end_tie_ok_timeout'] = bool(ok_cons and to_cons)        # both explain the end instant -> the board row decides
        if end_reason is None:
            end_reason = 'ok' if ok_cons else ('timeout' if to_cons else ('ok?' if hold is None else 'early_stop(user/soft/sensor/limit)'))
        R['end_reason_inferred'] = end_reason
        sb = (max(0.0, lb[0] - TB[1]), max(0.0, lb[1] - TB[0]))
        R['settle_measured'] = 0.5 * (sb[0] + sb[1]); R['settle_measured_iv'] = sb
        R['total_measured_iv'] = (max(TB[0], lb[0]), max(TB[1], lb[1]))
        # firmware 2-point decay estimate, evaluated at the board's own instants (t1 = T + 1 s, tE = T + timeout)
        if end_reason == 'timeout' or (to_cons and end_reason in (None, 'ok?')):
            Tqs = [T] if fin(T_known) else [T] + list(np.linspace(TB[0], TB[1], 7))   # T unknown -> envelope over its interval
            spread = [board_estimate(ts, As, Tq, timeout, thr, t_end_max) for Tq in Tqs]
            est = spread[0]; ok_ = [u for u in spread if fin(u['settle_est'])]
            if ok_ and fin(est['settle_est']):
                lo_ = min(u['settle_est'] - u['tol'] for u in ok_); hi_ = max(u['settle_est'] + u['tol'] for u in ok_)
                est['tol'] = max(est['settle_est'] - lo_, hi_ - est['settle_est'])
            est['borderline'] = any(u['borderline'] for u in spread) or (0 < len(ok_) < len(spread))
            post = ts >= T + EST_START_S
            F = decay_fit(ts[post], As[post], floor=0.5 * thr)
            if fin(F['lam']) and F['lam'] > 1e-4:                  # robust alternative: LS fit of ln(amp)
                est['lam_fit'] = F['lam']; est['settle_fit'] = (F['lnA0'] - math.log(thr)) / F['lam'] - T
            R['est'] = est
        if end_reason in ('ok', 'ok?'):
            R['settle_type'] = 'measured'; R['settle_s'] = R['settle_measured']
            iv['settle_s'] = sb; iv['total_s'] = R['total_measured_iv']; R['total_s'] = 0.5 * sum(R['total_measured_iv'])
        elif end_reason == 'timeout' and R['est'] and fin(R['est']['settle_est']):
            e = R['est']; R['settle_type'] = 'estimated'; R['settle_s'] = e['settle_est']; R['total_s'] = T + e['settle_est']
            iv['settle_s'] = (e['settle_est'] - e['tol'], e['settle_est'] + e['tol'])
            iv['total_s'] = (T + e['settle_est'] - e['tol'] - (TB[1] - TB[0]), T + e['settle_est'] + e['tol'] + (TB[1] - TB[0]))
            if e.get('borderline'):
                iv['settle_s'] = (-1.0, iv['settle_s'][1]); iv['total_s'] = (-1.0, iv['total_s'][1])
        else:
            R['settle_type'] = 'none'; iv['settle_s'] = (-1.0, -1.0); iv['total_s'] = (-1.0, -1.0)
            if end_reason == 'timeout' and R['est'] and R['est'].get('borderline'):
                hi_ = (R['est']['t1'] + 30.0)
                iv['settle_s'] = (-1.0, hi_); iv['total_s'] = (-1.0, T + hi_)
    # still_at: last tick (moving or settling) with amp >= thr, never -> 0 (:2059, :1691); estimated -> T + settle
    if R['settle_type'] == 'measured':
        sa = last_exceed_interval(t, [(A, thr, R_AMP)])
        if sa is None:                                          # never seen >= thr; it may still have held between t=0 and t[0]
            iv['still_at_s'] = (0.0, t[0] - BOARD_DT) if iv['start_amp_deg'][1] >= thr - R_AMP else (0.0, 0.0)
            if R['trace_starts_late']:                          # ส่วนต่อเพิ่ม: จุดแรกหาย → ไม่รู้มุมตอนเริ่ม อาจเกิน thr ก่อนจุดแรก
                iv['still_at_s'] = (0.0, max(0.0, t[0] - BOARD_DT))
        else:
            iv['still_at_s'] = (0.0 if sa[0] < t[0] else sa[0], sa[1])   # 0 also possible if it only held at t = 0
        R['still_at_s'] = 0.5 * (iv['still_at_s'][0] + iv['still_at_s'][1])
        R['still_at_wide'] = bool(iv['still_at_s'][1] - iv['still_at_s'][0] > 0.05)   # threshold touched between samples?
    elif R['settle_type'] == 'estimated':
        R['still_at_s'] = R['total_s']; iv['still_at_s'] = iv['total_s']
    elif R['settle_type'] == 'none':
        R['still_at_s'] = -1.0; iv['still_at_s'] = (-1.0, -1.0) if iv['total_s'][1] <= -1.0 else iv['total_s']
    return R


def _amp_at(ts, As, tq):
    """amp at a board instant: linear interpolation, or quadratic extrapolation (<= 18 ms past the last sample).
    Returns (value, error estimate)."""
    n = len(ts)
    if tq <= ts[0]:
        return float(As[0]), abs(As[min(1, n - 1)] - As[0])
    if tq >= ts[-1]:
        if tq - ts[-1] > 0.05:                                    # run did not reach this instant (no extrapolation)
            return NAN, NAN
        if n < 3:
            return float(As[-1]), abs(As[-1] - As[max(0, n - 2)])
        h = tq - ts[-1]
        q = float(np.polyval(np.polyfit(ts[-3:] - ts[-1], As[-3:], 2), h))
        lin = As[-1] + (As[-1] - As[-2]) / (ts[-1] - ts[-2]) * h
        return q, abs(q - lin) + 0.25 * abs(lin - As[-1])
    k = min(max(int(np.searchsorted(ts, tq)), 1), n - 1)
    curv = abs(As[min(k + 1, n - 1)] - 2 * As[k] + As[k - 1]) / 8 if n > 2 else 0.0
    return float(np.interp(tq, ts, As)), curv


def board_estimate(ts, As, T, timeout, thr, t_end_max):
    """Firmware 2-point decay estimate (Bord_1_Contoll.ino:1692-1699) evaluated at the board's own instants
    t1 = T + 1 s (:2069) and tE = T + timeout (:2073), with error propagation of the print rounding."""
    tE = (T + timeout) if timeout is not None else t_end_max
    t1 = T + EST_START_S
    A1, e1 = _amp_at(ts, As, t1); AE, eE = _amp_at(ts, As, tE)
    e = dict(t1=t1, A1=A1, t_end=tE, A_end=AE, settle_est=NAN, tol=NAN)
    if fin(A1) and fin(AE) and A1 > 0 and AE < A1 and AE > thr and (tE - t1) > 2.0:
        lam = math.log(A1 / AE) / (tE - t1)
        if lam > 1e-4:
            a_, b_, D = math.log(A1 / thr), math.log(A1 / AE), tE - t1
            tol = 1.5 * (abs(D * (b_ - a_) / b_ ** 2) * (2 * R_AMP + 2 * e1) / A1
                         + abs(D * a_ / b_ ** 2) * (2 * R_AMP + 2 * eE) / AE) + 0.01
            e.update(lam=lam, settle_est=t1 + math.log(A1 / thr) / lam - T, tol=tol)
    # borderline: the board may have taken the other branch (estimate vs none)
    e['borderline'] = bool(fin(AE) and fin(A1) and (abs(AE - thr) <= 2 * R_AMP + eE or abs((tE - t1) - 2.0) < 0.01
                                                  or abs(A1 - AE) <= 2 * R_AMP + e1 + eE))
    return e


def physics(df, rope_mm=None, mass_g=None, com_mm=None, cal_lf_mm=None, floor=0.2):
    """Period / effective length / damping from free-swing segments (cart parked), the board's model frequency
    from the amp identity, and the closed-loop effective decay when no free segment exists."""
    t = df['t_s'].to_numpy(float); th = df['theta_deg'].to_numpy(float); om = df['omega_dps'].to_numpy(float)
    A = df['amp_deg'].to_numpy(float)
    P = dict(board_model=w0_from_amp(df))
    bm = P['board_model']['w0']
    segs = still_cart_segments(df)
    P['free_segments'] = [(float(t[i]), float(t[j])) for i, j in segs]
    P['free'] = None
    if segs:
        i, j = max(segs, key=lambda s: t[s[1]] - t[s[0]])
        tt, tth, tom, tA = t[i:j + 1], th[i:j + 1], om[i:j + 1], A[i:j + 1]
        per = period_from_segment(tt, tth, tom, tA, min_amp=max(floor, 0.3))
        fit = decay_fit(tt, tA, floor=floor)
        pk_t, pk_a = half_cycle_peaks(tt, tth, tA, min_amp=max(floor, 0.3))
        lam_pk = NAN
        mm = pk_a >= floor if len(pk_a) else np.array([], bool)
        if mm.sum() >= 4:
            lam_pk = float(-np.polyfit(pk_t[mm], np.log(pk_a[mm]), 1)[0])
        # ต่างจากโค้ดอ้างอิง: ใช้ T0 (แก้ผลมุมใหญ่แล้ว) ไม่ใช่ T ดิบ → ζ ไม่เอียงสูงตอนแกว่งกว้าง (L_eff ก็ใช้ T0)
        wd = 2 * math.pi / per['T0_s'] if fin(per['T0_s']) else NAN
        lam = fit['lam']
        wn = math.sqrt(wd ** 2 + lam ** 2) if fin(wd) and fin(lam) else NAN
        zeta = lam / wn if fin(wn) and wn > 0 else NAN
        F = dict(segment=(float(tt[0]), float(tt[-1])), period=per, decay=fit, lam_peaks=lam_pk, n_peaks=int(len(pk_t)),
                 wn=wn, zeta=zeta, Q=1 / (2 * zeta) if fin(zeta) and zeta > 0 else NAN,
                 log_decrement=lam * per['T_s'] if fin(lam) and fin(per['T_s']) else NAN,
                 L_eff_mm=G * (per['T0_s'] / (2 * math.pi)) ** 2 * 1000 if fin(per['T0_s']) else NAN)
        if len(pk_t):
            ratio = pk_a / np.interp(pk_t, tt, tA)
            F['peak_over_amp_median'] = float(np.median(ratio)); F['peak_over_amp_range'] = (float(ratio.min()), float(ratio.max()))
        if fin(bm) and fin(wn):
            F['wn_over_w0_board'] = float(wn / bm)
        P['free'] = F
    else:                                                        # cart moving all the time (closed loop)
        fit = decay_fit(t, A, floor=max(floor, 0.3))
        C = dict(decay=fit, zeta_eff=fit['lam'] / bm if fin(bm) and fin(fit['lam']) else NAN,
                 zero_cross_period_forced=period_from_segment(t, th, om, A, min_amp=0.3))
        v = np.abs(df['v_mms'].to_numpy(float)); vc = float(v.max())
        isat = np.flatnonzero(v >= vc - R_V)
        if fin(bm) and vc > 1 and len(isat) >= 3 and t[isat[-1]] - t[0] > 0.3:
            # cart saturated at +-vc reverses twice per period: each reversal (dv = 2 vc) changes the amplitude by at most
            # 2 vc w0/g  ->  |dA/dt| <= 4 vc w0 /(g T0) = (2/pi) vc w0^2 / g   (upper bound, reversals assumed instant)
            m_ = t <= t[isat[-1]]
            C['sat_until_s'] = float(t[isat[-1]]); C['v_cap_mms'] = vc
            C['dAdt_measured_deg_s'] = float(-np.polyfit(t[m_], A[m_], 1)[0])
            C['dAdt_limit_deg_s'] = float((2 / math.pi) * (vc / 1000.0) * bm * bm / G / D2R)
            C['fraction_of_limit'] = C['dAdt_measured_deg_s'] / C['dAdt_limit_deg_s']
        P['closed_loop_effective'] = C
    ref = {}
    if rope_mm:
        ref['rope_mm'] = float(rope_mm)
        if com_mm is not None: ref['rope_plus_com_mm'] = float(rope_mm + com_mm)
        if mass_g:
            l = (rope_mm + COM_GUESS_MM) / 1000.0; m = max(mass_g, 20.0) / 1000.0
            ref['firmware_first_guess_Lf_mm'] = G / (G / l + WIRE_K / (m * l * l)) * 1000   # Bord_1_Contoll.ino:779-782
    if cal_lf_mm: ref['cal_Lf_mm'] = float(cal_lf_mm)
    P['reference_lengths'] = ref
    return P


FIELDS = ['profile_s', 'max_swing_moving_deg', 'max_swing_after_deg', 'start_amp_deg', 'settle_s', 'total_s', 'still_at_s',
          'final_err_mm', 'overshoot_mm', 'max_accel_mms2', 'vmax_mms']


def compare(R, row, eps=None):
    """board value (CSV/JSON row) must fall inside the interval predicted from the trace.
    Tolerance = the board's print rounding of that field (ROUND: a0/sa/fe/ov have only 2 decimals) + 0.0011."""
    out = []
    for f in FIELDS:
        if f not in R['iv']:
            continue
        lo, hi = R['iv'][f]
        try: b = float(row[f])
        except Exception: b = NAN
        e = (ROUND.get(f, 5e-4) + 0.0011) if eps is None else eps
        ok = fin(b) and lo - e <= b <= hi + e
        if f in R.get('unverifiable', ()):                       # e.g. trace starts late: report, do not judge
            ok = None
        out.append(dict(field=f, board=b, lo=lo, hi=hi, trace=R.get(f, NAN), ok=None if ok is None else bool(ok)))
    return out



def _f(v, n=3):
    if v is None: return '-'
    if isinstance(v, (tuple, list)): return '[' + ', '.join(_f(u, n) for u in v) + ']'
    if isinstance(v, (bool, np.bool_)): return str(bool(v))
    try:
        return ('%.' + str(n) + 'f') % v if np.isfinite(v) else 'nan'
    except Exception:
        return str(v)



# ================================================================== self-test (ตัวจำลองเฟิร์มแวร์ จากโค้ดอ้างอิง)
def _simulate(test='damp', w0=7.0, lam=0.08, A0=12.0, phase0=0.0, thr=1.0, hold=1.0, timeout=40.0, ends=(15.0, 310.0),
              vmax=60.0, amax=800.0, dwell=0.5, trips=1, w0_board=None, tphase=3, spm=160.0, v0=0.0, stop_at=None, t0_row=None, drop_first=0):
    """Firmware-faithful emulation of one OFF (open-loop) run at 500 Hz: nonlinear damped pendulum on the cart,
    trapezoid legs (Trap), step quantisation + KPOS (:2054), bookkeeping copied from :2058-2073 and :1670-1701,
    telemetry every 10th tick with the CSV print formats. Returns (board_row, trace_csv_bytes).
    v0: cart speed at the launch tick (launchPending keeps the pump speed, :1429-1436) - the OFF law removes it in one tick.
    stop_at: user STOP at this run time (handled before the tick's bookkeeping, :1900 -> finishRun).
    t0_row: dict(v=, a=) -> add the launch-tick telemetry sample at t = 0 that the board's bookkeeping does NOT count.
    drop_first: lose the first k telemetry samples (trace starts late)."""
    DT = BOARD_DT; wb = w0_board or w0; Lm = G / w0 ** 2; Ae, Be = ends
    th, om = A0 * D2R * math.cos(phase0), -A0 * D2R * w0 * math.sin(phase0)
    x0 = 0.5 * (Ae + Be) if test == 'damp' else Ae
    acc = x0 * spm; x = math.floor(acc + 0.5) / spm; vC = float(v0)
    legs = 2 * trips; leg = 0; parked = False; clk = 0.0; moving = test != 'damp'; moveEnd = 0.0 if test == 'damp' else 1e9

    def trap(frm, to):
        dd = abs(to - frm); s = 1.0 if to >= frm else -1.0
        if dd < vmax * vmax / amax: vp = math.sqrt(dd * amax); ta = vp / amax; tc = 0.0
        else: vp = vmax; ta = vmax / amax; tc = (dd - vmax * vmax / amax) / vmax
        return dict(x0=frm, s=s, vp=vp, ta=ta, tc=tc, T=2 * ta + tc, d=dd)

    def ev(p, q):
        if q <= 0: return p['x0'], 0.0
        if q < p['ta']: return p['x0'] + p['s'] * 0.5 * amax * q * q, p['s'] * amax * q
        if q < p['ta'] + p['tc']: return p['x0'] + p['s'] * (0.5 * amax * p['ta'] ** 2 + p['vp'] * (q - p['ta'])), p['s'] * p['vp']
        if q < p['T']:
            r = p['T'] - q; return p['x0'] + p['s'] * (p['d'] - 0.5 * amax * r * r), p['s'] * amax * r
        return p['x0'] + p['s'] * p['d'], 0.0

    def f(y, a_ms2):
        return y[1], -w0 * w0 * math.sin(y[0]) - 2 * lam * y[1] - a_ms2 / Lm * math.cos(y[0])

    prof = trap(Ae, Be) if moving else None
    target = x0
    A = float(amp_energy_deg(th / D2R, om / D2R, wb))
    mMove = A if test == 'damp' else 0.0; mAfter = mLastBad = mOver = mAcc = 0.0
    mStart = A; mLastSwing = 0.0 if (test == 'damp' or A >= thr) else -1.0; estA1, estT1 = -1.0, 0.0
    rows, tick, reason = [], 0, None
    if t0_row is not None:                                       # launch tick telemetry (state already 4/5, no bookkeeping)
        rows.append((0.0, x, t0_row.get('v', vC), th / D2R, om / D2R, A, t0_row.get('a', 0.0), 5 if test == 'damp' else 4,
                     0 if test == 'damp' else 1, 0, 0))
    while True:
        tick += 1; tt = tick * DT
        if stop_at is not None and tt >= stop_at:                # STOP is handled before this tick's bookkeeping
            reason = 'user_stop'; tEnd = tt; break
        xr, vr = target, 0.0
        if moving:                                               # shuttleRef (:1182-1203)
            if not parked:
                clk += DT; xr, vr = ev(prof, clk)
                if clk >= prof['T']:
                    parked = True; clk = 0.0
                    if leg + 1 >= legs: moveEnd = tt; moving = False; target = ev(prof, prof['T'])[0]
            else:
                xr, vr = ev(prof, prof['T']); clk += DT
                if clk >= dwell:
                    leg += 1; toB = (leg % 2) == 0
                    prof = trap(Ae if toB else Be, Be if toB else Ae); parked = False; clk = 0.0
        is_mov = moving
        vn = vr + KPOS_OPEN * (xr - x); aC = (vn - vC) / DT; vC = vn
        y = (th, om); am = aC / 1000.0
        k1 = f(y, am); k2 = f((y[0] + .5 * DT * k1[0], y[1] + .5 * DT * k1[1]), am)
        k3 = f((y[0] + .5 * DT * k2[0], y[1] + .5 * DT * k2[1]), am); k4 = f((y[0] + DT * k3[0], y[1] + DT * k3[1]), am)
        th += DT / 6 * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0]); om += DT / 6 * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])
        A = float(amp_energy_deg(th / D2R, om / D2R, wb))
        acc += vC * spm * DT; x = math.floor(acc + 0.5) / spm
        if A >= thr: mLastSwing = tt                             # :2059
        if is_mov: mMove = max(mMove, abs(th) / D2R)
        else: mAfter = max(mAfter, abs(th) / D2R)
        mOver = max(mOver, abs(x - target) if test == 'damp' else max(x - Be, Ae - x)); mAcc = max(mAcc, abs(aC))
        if is_mov:
            mLastBad = tt
        else:
            if estA1 < 0 and tt >= moveEnd + EST_START_S - 1e-9: estA1, estT1 = A, tt
            if not (A < thr and abs(vC) < SETTLE_V_MMS): mLastBad = tt
            if tt - mLastBad >= hold - 1e-9: reason = 'ok'
            elif tt - moveEnd >= timeout - 1e-9: reason = 'timeout'
        if reason:
            tEnd = tt; break
        if (tick + tphase) % 10 == 0:                            # telemetry (:2079-2094), states 4/5 only
            lg = ((leg + 1) | (128 if parked else 0) | (64 if leg % 2 else 0)) if is_mov else 0
            rows.append((tt, x, vC, th / D2R, om / D2R, A, aC, 4 if is_mov else 5, lg & 63, 1 if lg & 128 else 0, 1 if lg & 64 else 0))
        if tt > 400: raise RuntimeError('simulation did not finish')
    mv = min(moveEnd, tEnd)
    row = dict(profile_s=mv, max_swing_moving_deg=mMove, max_swing_after_deg=mAfter, overshoot_mm=mOver, max_accel_mms2=mAcc,
               final_err_mm=x - target, start_amp_deg=mStart, thr_deg=thr, settle_s=-1.0, total_s=-1.0, still_at_s=-1.0,
               settle_type='none', end_reason=reason)
    if test == 'damp':
        row['vmax_mms'] = 65.0                                   # damp rows store vCap (:1592); 65 = 780 rpm * 800 ppr / 60 / 160 spm
    if reason == 'ok':
        row.update(settle_type='measured', settle_s=mLastBad - mv if mLastBad > mv else 0.0, still_at_s=mLastSwing if mLastSwing > 0 else 0.0)
    elif reason == 'timeout' and estA1 > 0 and A < estA1 and A > thr and (tEnd - estT1) > 2.0:
        l_ = math.log(estA1 / A) / (tEnd - estT1)
        row.update(settle_type='estimated', settle_s=estT1 + math.log(estA1 / thr) / l_ - mv)
        row['still_at_s'] = mv + row['settle_s']
    if row['settle_s'] >= 0: row['total_s'] = mv + row['settle_s']
    buf = io.StringIO(); buf.write(','.join(COLS) + '\r\n')
    if drop_first: rows = rows[drop_first:]                      # first telemetry sample(s) lost on Wi-Fi
    for r in rows:                                               # print formats of web/index.html:1118
        buf.write('%.3f,%.2f,%.1f,%.3f,%.2f,%.3f,%.0f,%d,%d,%d,%d,0.000,0.000\r\n' % r)
    return row, ('\ufeff' + buf.getvalue()).encode('utf-8')


SELFTEST_CASES = [
    ('damp OFF, release at vertical (like the board), END_OK', dict(test='damp', w0=7.0, lam=0.10, A0=12.0, phase0=math.pi / 2, thr=1.0, hold=1.0, timeout=60)),
    ('damp OFF, release at turning point, timeout -> estimate', dict(test='damp', w0=7.8, lam=0.05, A0=10.0, thr=0.5, hold=1.0, timeout=12)),
    ('damp OFF, board w0 3% off (amp ripple)', dict(test='damp', w0=6.5, lam=0.12, A0=8.0, phase0=1.0, thr=0.7, hold=0.8, timeout=60, w0_board=6.5 * 1.03)),
    ('shuttle OFF x1 from still, END_OK', dict(test='shuttle', w0=6.5, lam=0.15, A0=0.05, thr=1.0, hold=1.0, timeout=60, vmax=52.0, dwell=0.6, trips=1)),
    ('shuttle OFF x2 swung start, timeout -> estimate', dict(test='shuttle', w0=7.2, lam=0.03, A0=6.0, phase0=2.0, thr=0.5, hold=1.0, timeout=8, vmax=58.0, dwell=0.5, trips=2, tphase=7)),
    ('shuttle OFF x1, large swing 25 deg, END_OK', dict(test='shuttle', w0=7.5, lam=0.25, A0=25.0, phase0=0.3, thr=1.0, hold=1.0, timeout=60, vmax=60.0, dwell=1.0, trips=1, tphase=5)),
    # added by the adversarial review: launch from the swing pump (Test_14 launchPending), early STOP, t = 0 launch sample
    ('damp OFF launched from the swing pump, v0 = +2 mm/s (Test_14)', dict(test='damp', w0=7.8, lam=0.2, A0=15.0, phase0=math.pi / 2, thr=1.0, hold=1.0, timeout=60, v0=2.0, tphase=2)),
    ('shuttle OFF swung start from the pump, v0 = -2 mm/s', dict(test='shuttle', w0=7.0, lam=0.15, A0=10.0, phase0=math.pi / 2, thr=1.0, hold=1.0, timeout=60, vmax=55.0, dwell=0.5, trips=1, v0=-2.0, tphase=9)),
    ('shuttle OFF x2 stopped by the user mid-leg (final_err = x - A)', dict(test='shuttle', w0=7.2, lam=0.1, A0=0.05, thr=1.0, hold=1.0, timeout=60, vmax=58.0, dwell=0.5, trips=2, stop_at=4.5, tphase=4)),
    ('damp OFF <= Test_13: t=0 sample shows the goIdle stop spike', dict(test='damp', w0=7.4, lam=0.15, A0=12.0, phase0=math.pi / 2, thr=1.0, hold=1.0, timeout=60, t0_row=dict(v=0.0, a=-900.0), tphase=0)),
    ('shuttle OFF swung start, first 3 samples lost (trace_starts_late -> a0 n/a)', dict(test='shuttle', w0=7.3, lam=0.12, A0=8.0, phase0=1.0, thr=1.0, hold=1.0, timeout=60, vmax=56.0, dwell=0.5, trips=1, drop_first=3, tphase=6)),
]


def round_like_board(row):
    """Round an emulated board row exactly like the board prints it (Bord_2_WebServer.ino:909 CSV / :875 JSON)."""
    nd = {'profile_s': 3, 'max_swing_moving_deg': 3, 'max_swing_after_deg': 3, 'settle_s': 3, 'total_s': 3, 'start_amp_deg': 2,
          'still_at_s': 2, 'final_err_mm': 2, 'overshoot_mm': 2, 'thr_deg': 2, 'max_accel_mms2': 0, 'vmax_mms': 1}
    return {k: (float(('%.' + str(nd[k]) + 'f') % v) if k in nd and isinstance(v, (int, float)) else v) for k, v in row.items()}


def selftest(verbose=True):
    n_bad = 0
    for name, kw in SELFTEST_CASES:
        row, raw = _simulate(**kw)
        df = _load_trace_ref(io.BytesIO(raw))
        P = physics(df)
        for T_known in (None, round(row['profile_s'], 3)):       # without and with the board's printed profile_s
            fr = P['free'] or {}
            R = recompute(df, thr=kw['thr'], hold=kw['hold'], timeout=kw['timeout'], test=kw['test'], end_reason=row['end_reason'],
                          ends=None if kw['test'] == 'damp' else (15.0, 310.0), w0=P['board_model']['w0'], T_known=T_known,
                          lam_free=(fr.get('decay') or {}).get('lam'),
                          ripple=abs(fr['wn_over_w0_board'] - 1) if fin(fr.get('wn_over_w0_board')) else None, mode=0, spm=160.0)
            res = compare(R, round_like_board(row))                # the board row as printed (2-decimal a0/sa/fe/ov)
            bad = [c for c in res if c['ok'] is False]
            n_bad += len(bad)
            print('[%s] %s | end=%s | T_known=%s' % ('PASS' if not bad else 'FAIL', name, row['end_reason'], T_known is not None))
            if verbose or bad:
                for c in res:
                    print('     %-22s board %-9s in [%s, %s]  %s' % (c['field'], _f(c['board']), _f(c['lo']), _f(c['hi']), 'n/a' if c['ok'] is None else 'ok' if c['ok'] else '<-- FAIL'))
        wb = kw.get('w0_board') or kw['w0']
        okw = abs(P['board_model']['w0'] / wb - 1) < 0.002
        n_bad += not okw
        line = '     board-model w0 %s (emulated %s) %s' % (_f(P['board_model']['w0'], 4), _f(wb, 4), 'ok' if okw else '<-- FAIL')
        if P['free'] and kw.get('stop_at') is None:
            F = P['free']; wd = math.sqrt(kw['w0'] ** 2 - kw['lam'] ** 2)
            okT = abs(F['period']['T0_s'] / (2 * math.pi / wd) - 1) < 0.004
            okl = abs(F['decay']['lam'] / kw['lam'] - 1) < 0.06
            n_bad += (not okT) + (not okl)
            line += ' | free T0 %s s (true %s) %s | lam %s (true %s) %s | zeta %s (true %s) | L_eff %s mm (true %s)' % (
                _f(F['period']['T0_s'], 4), _f(2 * math.pi / wd, 4), 'ok' if okT else '<-- FAIL', _f(F['decay']['lam'], 4), _f(kw['lam'], 4),
                'ok' if okl else '<-- FAIL', _f(F['zeta'], 4), _f(kw['lam'] / kw['w0'], 4), _f(F['L_eff_mm'], 1), _f(G / wd ** 2 * 1000, 1))
        print(line)
    print('SELFTEST %s (%d problem(s))' % ('PASSED' if n_bad == 0 else 'FAILED', n_bad))
    return n_bad == 0



# ================================================================== adapters: ต่อกับตาราง runs ของ gantry_data.py
FIELD_TH = {
    'profile_s': 'เวลาวิ่ง (จอดครั้งสุดท้าย)', 'max_swing_moving_deg': 'แกว่งสูงสุดตอนวิ่ง',
    'max_swing_after_deg': 'แกว่งสูงสุดหลังจอด', 'start_amp_deg': 'แกว่งตอนออกตัว', 'settle_s': 'เวลารอนิ่ง',
    'total_s': 'เวลารวม', 'still_at_s': 'หยุดแกว่งที่', 'final_err_mm': 'ตำแหน่งคลาดตอนจบ',
    'overshoot_mm': 'รถเลยปลาย/ออกห่าง', 'max_accel_mms2': 'ความเร่งสั่งสูงสุด', 'vmax_mms': 'เพดานความเร็ว (damp)',
    'end_timing': 'เวลาจบรอบสอดคล้องกับเหตุที่จบ',
}
FIELD_NOTE = {
    'profile_s': 'ระหว่างจุดสุดท้ายของ state 4 กับจุดแรกของ state 5',
    'max_swing_moving_deg': 'max|θ| ตอน state 4 (damp: = แกว่งตอนเริ่ม) · เผื่อยอดระหว่างจุดและที่ขอบช่วง',
    'max_swing_after_deg': 'max|θ| ตอน state 5 (damp: ทั้งรอบ)',
    'start_amp_deg': 'amp จุดแรก (0–18 ms หลังออกตัว) ถอยผลจากรถเริ่มขยับ · เผื่อความเร็วรถตอนออกตัวจากตัวเขย่า ≤ 3 mm/s',
    'settle_s': 'tick สุดท้ายที่ amp ≥ thr หรือ |v| ≥ 5 mm/s หลังจอด (ประมาณ: ฟิต exp 2 จุดแบบบอร์ด)',
    'total_s': 'เวลาวิ่ง + เวลารอนิ่ง',
    'still_at_s': 'tick สุดท้ายที่ amp ≥ thr นับจากออกตัว',
    'final_err_mm': 'x จุดสุดท้าย − เป้า (ปลายเที่ยวสุดท้าย · หยุดก่อนจอดสุดท้าย = A · damp: จุดเริ่ม)',
    'overshoot_mm': 'max(x − B, A − x) · damp: max|x − x0|',
    'max_accel_mms2': 'บอร์ด ≥ กราฟ (กราฟเห็นแค่ 1 ใน 10 tick)',
    'vmax_mms': 'damp: เพดานความเร็ว = max|v| ถ้ารถวิ่งชนเพดาน',
}
WHY_NA = {   # ทำไมช่องนี้เช็กจากกราฟไม่ได้ (ok = None)
    'start_amp_deg': 'ไม่เห็นต้นรอบ (จุดแรกของกราฟหาย/กราฟเริ่มกลางรอบ) → แกว่งตอนออกตัวเช็กไม่ได้',
    'max_swing_moving_deg': 'ไม่เห็นต้นรอบ → มุมตอนเริ่มของ damp เช็กไม่ได้',
    'overshoot_mm': 'ไม่เห็นต้นรอบ → ไม่รู้จุดเริ่ม x0 ของ damp',
    'final_err_mm': 'ไม่เห็นต้นรอบ → ไม่รู้จุดเริ่ม x0 ของ damp',
}


def _getter(row):
    if isinstance(row, dict):
        return lambda k, d=NAN: row.get(k, d)
    return lambda k, d=NAN: row[k] if k in row.index else d


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return NAN
    return f if math.isfinite(f) else NAN


def _quiet(fn, *a, **kw):
    """เรียกฟังก์ชันคำนวณแบบไม่พิมพ์คำเตือน numpy (ค่าเฉลี่ยของช่วงว่าง ฯลฯ ได้ NaN ตามตั้งใจ)"""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        with np.errstate(all='ignore'):
            return fn(*a, **kw)


def prepare(tr):
    """DataFrame จาก gantry_data.load_trace → (กราฟช่วงที่ยาวที่สุด เฉพาะ state 4/5 คอลัมน์ COLS, จำนวนช่วง)"""
    if tr is None or not len(tr):
        return pd.DataFrame(columns=COLS), 0
    nseg = int(tr['segment'].nunique()) if 'segment' in tr.columns else 1
    df = tr
    if nseg > 1:
        df = tr[tr['segment'] == tr['segment'].value_counts().sort_index().idxmax()]
    df = df.copy()
    for c in COLS:
        if c not in df.columns:
            df[c] = np.nan
    df = df[df['state'].isin([4, 5])][COLS].astype('float64').reset_index(drop=True)
    return df, nseg


def check_run(tr, row):
    """เทียบค่าในแถวผลของบอร์ดกับช่วง [lo, hi] ที่คำนวณจากกราฟ (recompute ของโค้ดอ้างอิง)
    row = แถวของตาราง runs (pandas Series หรือ dict ที่มีชื่อคอลัมน์แบบ CSV + test/end_reason_name/hold_s/timeout_s/end_A_mm/end_B_mm
          + mode, cfg_spm ถ้ามี)
    คืน (checks: list ของ dict ต่อช่อง, info: dict ข้อมูลประกอบของรอบ)
    ok = True ตรง / False ไม่ตรง / None เช็กจากกราฟนี้ไม่ได้ (บอกเหตุผลใน note) · one_sided = เช็กได้แค่ขอบล่าง"""
    g = _getter(row)
    df, nseg = prepare(tr)
    info = dict(sampling=_quiet(sampling_report, df) if len(df) >= 2 else {}, kin=_quiet(kinematic_checks, df) if len(df) else {},
                segments=nseg, partial_start=False, late_start=False, why='', w0_board_model=NAN, R=None)
    if nseg > 1:
        info['why'] = 'กราฟมี %d ช่วง (t_s ย้อนกลับ = เบราว์เซอร์เอารอบใหม่ที่ Run# ซ้ำมาต่อในไฟล์เดียวกัน) → ไม่เทียบ' % nseg
        return [], info
    if len(df) < 3:
        info['why'] = 'กราฟมีน้อยกว่า 3 จุด'
        return [], info
    t = df['t_s'].to_numpy(float)
    P = _quiet(physics, df)
    fr = P['free'] or {}
    test = str(g('test', '')) if str(g('test', '')) in ('damp', 'shuttle', 'move') else None
    endn = g('end_reason_name', None)
    endn = endn if endn in END_NAMES else None
    thr, hold, tout = _num(g('thr_deg')), _num(g('hold_s')), _num(g('timeout_s'))
    A_, B_ = _num(g('end_A_mm')), _num(g('end_B_mm'))
    T_known = _num(g('profile_s'))
    md, spm = _num(g('mode')), _num(g('cfg_spm'))
    ends = (A_, B_) if fin(A_) and fin(B_) else None
    R = _quiet(recompute, df, thr=thr if fin(thr) else None, hold=hold if fin(hold) else None,
               timeout=tout if fin(tout) else None, test=test, ends=ends, end_reason=endn, w0=P['board_model']['w0'],
               T_known=T_known if fin(T_known) else None, lam_free=(fr.get('decay') or {}).get('lam'),
               ripple=abs(fr['wn_over_w0_board'] - 1) if fin(fr.get('wn_over_w0_board')) else None,
               mode=int(md) if fin(md) else None, spm=spm if fin(spm) else None)
    iv = R['iv']
    partial, late = bool(R.get('trace_partial')), bool(R.get('trace_starts_late'))
    info.update(w0_board_model=P['board_model']['w0'], R=R, hold_inferred=R.get('hold_s_inferred'), partial_start=partial,
                late_start=late, ends_source=R.get('ends_source'))
    checks = []
    for f in FIELDS:
        if f not in iv:
            if f in ('overshoot_mm', 'final_err_mm') and test == 'shuttle' and not R.get('ends'):
                checks.append(dict(field=f, field_th=FIELD_TH[f], board=_num(g(f)), trace=NAN, lo=NAN, hi=NAN, diff=NAN, ok=None,
                                   one_sided=False, note='ไม่รู้ตำแหน่งปลายราง A/B (ไม่มีคำสั่งในไฟล์ JSON และเดาจากกราฟไม่ได้)'))
            continue
        lo, hi = float(iv[f][0]), float(iv[f][1])
        b, trv = _num(g(f)), _num(R.get('max_speed_mms' if f == 'vmax_mms' else f))
        eps = ROUND.get(f, 5e-4) + 0.0011                         # ทศนิยมที่บอร์ดพิมพ์ช่องนั้น + 0.0011 (เหมือน compare ของโค้ดอ้างอิง)
        note = FIELD_NOTE.get(f, '')
        one = not math.isfinite(hi)
        inferred = f in ('overshoot_mm', 'final_err_mm') and test == 'shuttle' and str(R.get('ends_source', '')).startswith('inferred')
        if inferred:
            note = 'ปลายราง A/B เดาจากจุดจอดในกราฟ (แม่นเฉพาะ OFF · เผื่อ ±%.3f mm) · ' % max(R.get('ends_unc', (0, 0))) + note
        if (late or partial) and f in ('max_swing_moving_deg', 'max_swing_after_deg', 'overshoot_mm', 'max_accel_mms2',
                                       'start_amp_deg', 'still_at_s', 'settle_s', 'total_s', 'final_err_mm'):
            note = 'กราฟเริ่มช้า (จุดแรก t = %.2f s) · ' % t[0] + note
        if not fin(b):
            ok, note = None, 'บอร์ดไม่มีค่า'
        elif inferred and (f == 'final_err_mm' or not (fin(md) and int(md) == 0)):
            ok, note = None, ('ไม่รู้ปลายราง A/B จริง (ไม่มีคำสั่งในไฟล์ JSON) → ตำแหน่งคลาดเทียบเป้าเช็กไม่ได้' if f == 'final_err_mm' else
                              'ไม่รู้ปลายราง A/B (ไม่มีคำสั่งในไฟล์ JSON) และรอบเปิดระบบเดาจากจุดจอดไม่ได้แม่น → เช็กไม่ได้')
        elif f in R.get('unverifiable', ()):
            ok, note = None, WHY_NA.get(f, 'เช็กจากกราฟนี้ไม่ได้') + ' (t แรก = %.2f s)' % t[0]
        elif f == 'max_accel_mms2':
            ok, one = bool(b >= lo - eps), True
            if ok and b > hi + eps:
                note = 'บอร์ดเห็นยอดสั้น ๆ ที่กราฟ 50 Hz ไม่เห็น (+%.0f mm/s²) — ไม่ถือว่าผิด' % (b - trv)
        else:
            ok = bool(lo - eps <= b <= hi + eps)
            if one:
                note = 'เช็กได้แค่ขอบล่าง (บอร์ด ≥ กราฟ) · ' + note
        checks.append(dict(field=f, field_th=FIELD_TH.get(f, f), board=b, trace=trv, lo=lo, hi=hi,
                           diff=(b - trv) if fin(b) and fin(trv) else NAN, ok=ok, one_sided=bool(one and ok is not None), note=note))
    c_ok, c_to = R.get('end_consistent_with_ok'), R.get('end_consistent_with_timeout')
    if endn == 'ok' and c_ok is not None:
        checks.append(dict(field='end_timing', field_th=FIELD_TH['end_timing'], board=NAN, trace=float(t[-1]), lo=NAN, hi=NAN,
                           diff=NAN, ok=bool(c_ok), one_sided=False,
                           note='จบเพราะนิ่งครบ hold %.2f s → จุดสุดท้ายของกราฟต้องอยู่ราว "tick สุดท้ายที่ยังไม่นิ่ง + hold"' % hold))
    elif endn == 'timeout' and c_to is not None:
        checks.append(dict(field='end_timing', field_th=FIELD_TH['end_timing'], board=NAN, trace=float(t[-1]), lo=NAN, hi=NAN,
                           diff=NAN, ok=bool(c_to), one_sided=False,
                           note='จบเพราะหมดเวลา %.1f s หลังจอด → จุดสุดท้ายของกราฟต้องอยู่ราว T + timeout' % tout))
    return checks, info


def _forced_response(t, th_ss, W, lam):
    """การตอบสนองของ θ'' + 2λθ' + ω²θ = ω²·θ_ss(t) เริ่มจากนิ่งที่ t[0] (θ_ss คงที่ในแต่ละช่วงระหว่างจุด) สำหรับ ω หลายค่าพร้อมกัน
    ใช้ผลเฉลยแม่นตรงของระบบอันดับ 2 ต่อช่วง (ไม่มี error จากการอินทิเกรตเชิงตัวเลข) → array (len(t), len(W))"""
    n = len(t); dt = np.diff(t)
    wd = np.sqrt(np.maximum(W * W - lam * lam, 1e-12))
    f = np.zeros((n, len(W))); z1 = np.zeros(len(W)); z2 = np.zeros(len(W))
    for k in range(n - 1):
        e = math.exp(-lam * dt[k]); c = np.cos(wd * dt[k]); s_ = np.sin(wd * dt[k])
        p1, p2 = z1 - th_ss[k], z2
        z1 = th_ss[k] + e * (p1 * (c + lam / wd * s_) + p2 * s_ / wd)
        z2 = e * (p2 * (c - lam / wd * s_) - p1 * W * W / wd * s_)
        f[k + 1] = z1
    return f, wd


def kick_scale_fit(df, w_guess, lam=0.0, t_after=3.0, span=0.03, max_deg=15.0, t_max=25.0):
    """สเกล k ของมุมที่บันทึก เทียบกับการตอบสนองทางฟิสิกส์ของลูกตุ้มต่อการเร่งของรถที่สั่ง (เช็กที่ไวต่อ "ขนาด" และ "เครื่องหมาย" ของมุม)
    แบบจำลองเชิงเส้น: θ'' + 2λθ' + ω²θ = −(ω²/g)·a_รถ   (θ องศา, a_รถ = Δv/Δt ระหว่างจุดจากคอลัมน์ v ที่สั่ง)
    θ_บันทึก(t) ≈ k·f(t) + c1·h1(t) + c2·h2(t) + c0
      f = การตอบสนองต่อ a_รถ เริ่มจากนิ่งที่จุดแรก (มุมถูกต้อง → k = 1) · h1, h2 = การแกว่งอิสระที่หน่วง (รับการแกว่งเดิมที่จุดแรก)
      c0 = offset · ω (±span รอบ w_guess) และ λ (0–0.6 1/s) หาบนกริด เลือกชุดที่เหลือ residual น้อยสุด
    ใช้ช่วงวิ่งทั้งหมด (state 4) + ต้นช่วงรอนิ่ง t_after วินาที · มุมต้องไม่เกิน max_deg (แบบจำลองเชิงเส้น)
    ใช้กับรอบ OFF ที่ออกตัวจากนิ่ง (รถวิ่งตามโปรไฟล์ ไม่ขึ้นกับ θ และมุมเล็ก) · ข้อจำกัด: θ ในไฟล์มาจาก observer
    ที่มีโมเดลลูกตุ้มช่วยประมาณ จึงไม่ใช่การสอบเทียบอิสระ 100%
    คืน dict(k, r2, rms_deg, w_fit, w_ratio, lam_fit, f_peak_deg, n, t0, t1, why)"""
    out = dict(k=NAN, r2=NAN, rms_deg=NAN, w_fit=NAN, w_ratio=NAN, lam_fit=NAN, f_peak_deg=NAN, n=0, t0=NAN, t1=NAN, why='')
    if df is None or len(df) < 20 or not fin(w_guess) or w_guess <= 0:
        out['why'] = 'กราฟสั้น/ไม่รู้คาบ'
        return out
    t = df['t_s'].to_numpy(float); st = df['state'].to_numpy(); v = df['v_mms'].to_numpy(float)
    th = df['theta_deg'].to_numpy(float)
    i4 = np.flatnonzero(st == 4)
    if len(i4) < 10:
        out['why'] = 'ไม่มีช่วงวิ่ง'
        return out
    t1 = min(t[i4[-1]] + t_after, t[0] + t_max)
    m = (t <= t1) & np.isfinite(v) & np.isfinite(th)
    t, v, th = t[m], v[m], th[m]
    n = len(t)
    if n < 20:
        out['why'] = 'จุดน้อยเกินไป'
        return out
    if float(np.max(np.abs(th))) > max_deg:
        out['why'] = 'มุมเกิน %g° (แบบจำลองเชิงเส้นใช้ไม่ได้)' % max_deg
        return out
    dt = np.diff(t)
    u = np.diff(v) / np.maximum(dt, 1e-6)                        # ความเร่งรถระหว่างจุด (mm/s²) แบบคงที่ต่อช่วง
    th_ss = -(u / 1000.0) / G / D2R                              # มุมสมดุลตอนเร่งคงที่ (องศา) = −a/g ไม่ขึ้นกับ ω
    tau = t - t[0]
    ss_tot = float(np.sum((th - th.mean()) ** 2))
    if ss_tot <= 0:
        out['why'] = 'มุมไม่เปลี่ยนเลย'
        return out

    def scan(W, lams):
        best = None
        for lm in lams:
            f, wd = _forced_response(t, th_ss, W, lm)
            for j in range(len(W)):
                ex = np.exp(-lm * tau)
                X = np.column_stack([f[:, j], ex * np.cos(wd[j] * tau), ex * np.sin(wd[j] * tau), np.ones(n)])
                coef = np.linalg.lstsq(X, th, rcond=None)[0]
                ss = float(np.sum((th - X @ coef) ** 2))
                if best is None or ss < best[0]:
                    best = (ss, float(W[j]), float(lm), coef, float(np.max(np.abs(f[:, j]))))
        return best
    lams = sorted(set([round(float(lam), 4) if fin(lam) and 0 < lam < 1 else 0.0] + [round(x, 2) for x in np.arange(0.0, 0.61, 0.05)]))
    b1 = scan(w_guess * (1.0 + np.linspace(-span, span, 31)), lams)
    b2 = scan(b1[1] * (1.0 + np.linspace(-0.003, 0.003, 13)), [b1[2]])
    ss, w_fit, lm, coef, fp = b2 if b2[0] <= b1[0] else b1
    out.update(k=float(coef[0]), r2=float(1 - ss / ss_tot), rms_deg=math.sqrt(ss / n), w_fit=w_fit, w_ratio=w_fit / w_guess,
               lam_fit=lm, f_peak_deg=fp, n=int(n), t0=float(t[0]), t1=float(t[-1]))
    if fp < 0.3:
        out['why'] = 'รถเร่งน้อยเกินไป (ลูกตุ้มตอบสนอง < 0.3°)'
    return out


PHYS_KEYS = ['kind', 'free_from_s', 'free_to_s', 'free_len_s', 'n_periods', 'T_s', 'T_sd_s', 'A_mean_deg', 'T0_s', 'L_eff_mm',
             'lam_per_s', 'tau_s', 'decay_r2', 'lam_early', 'lam_late', 'coulomb_deg_per_s', 'r2_lin_exp', 'r2_lin_coulomb',
             'lam_peaks_per_s', 'n_peaks', 'zeta', 'Q', 'log_dec', 'peak_over_amp_median', 'wn_over_w0_board',
             'w0_board', 'T_board_model_s', 'Lf_board_model_mm', 'amp_resid_rms_deg', 'amp_resid_max_deg',
             'closed_shape', 'closed_lam_per_s', 'closed_tau_s', 'closed_r2_exp', 'closed_r2_lin', 'closed_zeta_eff', 'forced_T_s',
             'sat_until_s', 'v_cap_mms', 'dAdt_measured_deg_s', 'dAdt_limit_deg_s', 'fraction_of_limit', 'closed_last_above_thr_s',
             'kick_k', 'kick_r2', 'kick_rms_deg', 'kick_w_ratio', 'kick_f_peak_deg', 'kick_n', 'kick_L_eff_mm', 'kick_l_geom_mm',
             'kick_k_expected', 'kick_scale',
             'rope_mm', 'L_rope_plus5_mm', 'L_rope_plus_com_mm', 'cal_Lf_mm', 'Lf_first_guess_mm']


def physics_row(tr, row):
    """เช็กฟิสิกส์จากกราฟ 1 รอบ → dict แบน ๆ (1 แถวของ physics_check.csv) ใช้ physics() ของโค้ดอ้างอิง + kick_scale_fit"""
    g = _getter(row)
    out = {k: NAN for k in PHYS_KEYS}
    out['kind'] = ''
    out['closed_shape'] = ''
    out['n_periods'] = 0
    out['n_peaks'] = 0
    out['kick_n'] = 0
    rope, mass, com, auto, cal = (_num(g('rope_mm')), _num(g('mass_g')), _num(g('cfg_com')), _num(g('cfg_auto')),
                                  _num(g('cal_Lf_mm')))
    out.update(rope_mm=rope, L_rope_plus5_mm=rope + COM_GUESS_MM if fin(rope) else NAN, cal_Lf_mm=cal,
               L_rope_plus_com_mm=rope + com if fin(rope) and fin(com) and fin(auto) and auto < 0.5 else NAN)
    df, nseg = prepare(tr)
    if nseg > 1:
        out['kind'] = 'กราฟมีหลายช่วง (ไม่วิเคราะห์)'
        return out
    if len(df) < 10:
        out['kind'] = 'กราฟสั้นเกินไป'
        return out
    P = _quiet(physics, df, rope_mm=rope if fin(rope) else None, mass_g=mass if fin(mass) else None,
               com_mm=com if fin(com) and fin(auto) and auto < 0.5 else None, cal_lf_mm=cal if fin(cal) else None)
    bm = P['board_model']
    out.update(w0_board=bm['w0'], T_board_model_s=bm['T0_s'], Lf_board_model_mm=bm['Lf_mm'],
               amp_resid_rms_deg=bm['resid_rms_deg'], amp_resid_max_deg=bm['resid_max_deg'])
    out['Lf_first_guess_mm'] = P['reference_lengths'].get('firmware_first_guess_Lf_mm', NAN)
    F = P['free']
    if F:
        pr, dc = F['period'], F['decay']
        out.update(kind='แกว่งอิสระ (รถจอด)', free_from_s=F['segment'][0], free_to_s=F['segment'][1],
                   free_len_s=F['segment'][1] - F['segment'][0], n_periods=pr['n'], T_s=pr['T_s'], T_sd_s=pr['T_sd'],
                   A_mean_deg=pr['A_mean_deg'], T0_s=pr['T0_s'], L_eff_mm=F['L_eff_mm'], lam_per_s=dc['lam'], tau_s=dc['tau_s'],
                   decay_r2=dc['r2_log'], lam_early=dc['lam_early'], lam_late=dc['lam_late'],
                   coulomb_deg_per_s=dc['coulomb_deg_per_s'], r2_lin_exp=dc['r2_lin_exp'], r2_lin_coulomb=dc['r2_lin_coulomb'],
                   lam_peaks_per_s=F['lam_peaks'], n_peaks=F['n_peaks'], zeta=F['zeta'], Q=F['Q'], log_dec=F['log_decrement'],
                   peak_over_amp_median=F.get('peak_over_amp_median', NAN), wn_over_w0_board=F.get('wn_over_w0_board', NAN))
    md = _num(g('mode'))
    test = str(g('test', ''))
    # ---- สเกลมุม (ไวต่อขนาด/เครื่องหมาย): รอบ OFF ไป-กลับ รถวิ่งตามโปรไฟล์ที่ไม่ขึ้นกับ θ → ฟิตมุมกับการตอบสนองต่อการเร่งของรถ
    a0_ = float(df['amp_deg'].iloc[0]) if len(df) else NAN
    if fin(md) and int(md) == 0 and test == 'shuttle' and not bool(g('swung', False)) and fin(a0_) and a0_ < SWING_GO_DEG:
        wg = F['wn'] if F and fin(F.get('wn')) else bm['w0']
        lamg = (F['decay']['lam'] if F and fin(F['decay'].get('lam')) else 0.0)
        K = _quiet(kick_scale_fit, df, wg, lamg)
        if not K['why']:
            out.update(kick_k=K['k'], kick_r2=K['r2'], kick_rms_deg=K['rms_deg'], kick_w_ratio=K['w_ratio'],
                       kick_f_peak_deg=K['f_peak_deg'], kick_n=K['n'])
            # ลวด/สาย MPU แข็ง (สปริง K) ทำให้แกว่งเร็วกว่า √(g/l) แต่แรงจากการเร่งของรถยังเป็น a/l
            # → ต่อให้มุมถูกเป๊ะ k = (g/l)/ω² = L_eff/l (ลูกตุ้มแข็งเกร็ง: k = mgl/(mgl + K))
            # → สเกลมุม = k·l/L_eff · l ≈ เชือก + 5 mm (ไม่รู้ CoM จริง → คลาด ~±5% ต่อ CoM ±8 mm)
            if fin(K['w_fit']) and K['w_fit'] > 0:
                Le = G / K['w_fit'] ** 2 * 1000.0
                out.update(kick_L_eff_mm=Le)
                if fin(rope) and rope > 0:
                    lg = rope + COM_GUESS_MM
                    out.update(kick_l_geom_mm=lg, kick_k_expected=Le / lg, kick_scale=K['k'] * lg / Le)
    C = P.get('closed_loop_effective')
    # เปิดระบบ + หยุดแกว่งอยู่กับที่: รถขยับดูดการแกว่งตั้งแต่เริ่ม → อัตราลดแอมพลิจูดของระบบคุม
    # (ไป-กลับไม่คิด: แอมพลิจูดช่วงวิ่งถูกการเอนตอนเร่ง/เบรกครอบไว้ ฟิตแล้วไม่ได้ความหมายทางความหน่วง)
    if C is not None and fin(md) and int(md) == 1 and test == 'damp':
        dc = C['decay']
        out.update(kind='เปิดระบบ (หยุดแกว่งอยู่กับที่)', closed_lam_per_s=dc['lam'], closed_tau_s=dc['tau_s'],
                   closed_r2_exp=dc['r2_lin_exp'], closed_r2_lin=dc['r2_lin_coulomb'], closed_zeta_eff=C['zeta_eff'],
                   forced_T_s=C['zero_cross_period_forced']['T_s'], sat_until_s=C.get('sat_until_s', NAN),
                   v_cap_mms=C.get('v_cap_mms', NAN), dAdt_measured_deg_s=C.get('dAdt_measured_deg_s', NAN),
                   dAdt_limit_deg_s=C.get('dAdt_limit_deg_s', NAN), fraction_of_limit=C.get('fraction_of_limit', NAN))
        tt_, aa_ = df['t_s'].to_numpy(float), df['amp_deg'].to_numpy(float)
        if not fin(out['closed_lam_per_s']):
            # ส่วนต่อเพิ่มจากโค้ดอ้างอิง: decay_fit ต้องการช่วง ≥ 1 s แต่เปิดระบบบางรอบหายแกว่งเร็วกว่านั้น
            # → ฟิต ln(amp) เฉพาะจุดที่ amp ≥ 0.3° ถ้ามี ≥ 5 จุดและยาว ≥ 0.2 s (บอกไว้ในคอลัมน์ kind)
            m_ = np.isfinite(aa_) & (aa_ >= 0.3)
            if m_.sum() >= 5 and tt_[m_][-1] - tt_[m_][0] >= 0.2:
                x_, y_ = tt_[m_], aa_[m_]
                p_ = np.polyfit(x_, np.log(y_), 1); q_ = np.polyfit(x_, y_, 1)
                ssA = float(np.sum((y_ - y_.mean()) ** 2))
                lam_ = float(-p_[0])
                if lam_ > 0 and ssA > 0:
                    out.update(closed_lam_per_s=lam_, closed_tau_s=1.0 / lam_,
                               closed_zeta_eff=lam_ / bm['w0'] if fin(bm['w0']) else NAN,
                               closed_r2_exp=float(1 - np.sum((y_ - np.exp(np.polyval(p_, x_))) ** 2) / ssA),
                               closed_r2_lin=float(1 - np.sum((y_ - np.polyval(q_, x_)) ** 2) / ssA),
                               kind='เปิดระบบ (หยุดแกว่งอยู่กับที่ · ฟิตช่วงสั้น < 1 s)')
        thr = _num(g('thr_deg'))
        if fin(thr):
            ab = np.flatnonzero(np.isfinite(aa_) & (aa_ >= thr))
            out['closed_last_above_thr_s'] = float(tt_[ab[-1]]) if len(ab) else 0.0
        # รูปการลด: ถ้าเส้นตรงฟิตดีกว่า exponential (รถชนเพดานความเร็ว = bang-bang) ค่า τ/ζ "เทียบเท่า" ไม่มีความหมาย → ไม่รายงาน
        r2e, r2l = out['closed_r2_exp'], out['closed_r2_lin']
        if fin(r2e) and fin(r2l):
            if r2l > r2e:
                out['closed_shape'] = 'เส้นตรง (ชนเพดานความเร็ว)'
                out.update(closed_tau_s=NAN, closed_zeta_eff=NAN)
            else:
                out['closed_shape'] = 'exponential'
    if not out['kind']:
        out['kind'] = 'ไม่มีช่วงรถจอดนิ่ง ≥ 2 s'
    return out


# ================================================================== ความสอดคล้องภายในแถว (ทุกแถว ไม่ต้องมีกราฟ)
def row_invariants(row):
    """เช็กว่าค่าใน 1 แถวผลสอดคล้องกันเองตามนิยามของเฟิร์มแวร์ (sendResult) → list ของ dict(check, ok, detail)
    ใช้ได้กับทุกแถว รวม legacy (โค้ดเก็บผลเหมือนเดิมตั้งแต่ v7) · เผื่อทศนิยมที่ CSV ปัดแล้ว
    (กฎชุดเดียวกับ "data-trust check 8" ของ research_recompute)"""
    g = _getter(row)
    out = []

    def chk(name, ok, detail=''):
        out.append(dict(check=name, ok=bool(ok), detail=detail))
    test = str(g('test', ''))
    endc, setc = _num(g('end_reason')), _num(g('settle_type'))
    T, st, tt, sa = _num(g('profile_s')), _num(g('settle_s')), _num(g('total_s')), _num(g('still_at_s'))
    mm, ma, a0 = _num(g('max_swing_moving_deg')), _num(g('max_swing_after_deg')), _num(g('start_amp_deg'))
    d, n, sl, mode = _num(g('dist_mm')), _num(g('trips')), _num(g('soft_limit')), _num(g('mode'))
    ov, fe, ac = _num(g('overshoot_mm')), _num(g('final_err_mm')), _num(g('max_accel_mms2'))
    swung = bool(g('swung', False))
    if not (fin(endc) and fin(setc)):
        return out
    chk('settle −1 ⇔ total −1 ⇔ settle_type none', (st == -1) == (tt == -1) == (setc == 0), 'st=%s tt=%s set=%s' % (st, tt, setc))
    if fin(st) and st >= 0:
        chk('total = profile + settle', fin(tt) and fin(T) and abs(tt - (T + st)) <= 0.0016, 'T=%s st=%s tt=%s' % (T, st, tt))
    chk('จบแบบนิ่งแล้ว ⇔ settle_type = measured', (endc == 0) == (setc == 1), 'end=%s set=%s' % (endc, setc))
    if endc == 0:
        chk('นิ่งแล้ว → 0 ≤ still_at ≤ total', fin(sa) and sa >= 0 and fin(tt) and sa <= tt + 0.006, 'sa=%s tt=%s' % (sa, tt))
    if setc == 2:
        chk('settle แบบประมาณ → จบแบบหมดเวลา และ still_at = total', endc == 1 and fin(sa) and fin(tt) and abs(sa - tt) <= 0.0061,
            'end=%s sa=%s tt=%s' % (endc, sa, tt))
    if endc not in (0, 1):
        chk('จบแบบอื่น → settle/total/still_at = −1', setc == 0 and st == -1 and tt == -1 and sa == -1,
            'set=%s st=%s tt=%s sa=%s' % (setc, st, tt, sa))
    if test == 'damp':
        chk('damp: profile = 0, dist = 0, trips = 0, swung = 0',
            fin(T) and abs(T) <= 0.0006 and fin(d) and abs(d) <= 0.051 and n == 0 and not swung,
            'T=%s d=%s n=%s swung=%s' % (T, d, n, swung))
        chk('damp: max_swing_moving = start_amp', fin(mm) and fin(a0) and abs(mm - a0) <= 0.0056, 'mm=%s a0=%s' % (mm, a0))
        if mode == 0 and endc in (0, 1) and fin(st) and st >= 0:
            chk('damp OFF: still_at = settle (รถจอด เงื่อนไขความเร็วไม่มีผล)', fin(sa) and abs(sa - st) <= 0.0061, 'sa=%s st=%s' % (sa, st))
        if mode == 0 and endc in (0, 1):
            chk('damp OFF: รถไม่ขยับ (overshoot ≈ 0, final_err ≈ 0)', fin(ov) and abs(ov) <= 0.06 and fin(fe) and abs(fe) <= 0.06,
                'ov=%s fe=%s' % (ov, fe))
    if mode == 1 and fin(sl):
        chk('เปิดระบบ: soft_limit = 1 ⇔ จบแบบชนขอบ', (sl == 1) == (endc == 3), 'sl=%s end=%s' % (sl, endc))
    if test == 'shuttle' and endc != 5 and fin(a0):
        chk('ไป-กลับ: swung = 1 ⇔ แกว่งตอนออกตัว ≥ 1.5°', (a0 >= 1.495) if swung else (a0 < 1.505), 'swung=%s a0=%s' % (swung, a0))
    if endc == 5:
        chk('ไม่นิ่งก่อนเริ่ม → T/mm/ma/ov/fe/ac = 0',
            all(fin(v) and abs(v) < 1e-9 for v in (T, mm, ma, ov, fe, ac)))
    return out


# ================================================================== self-test ของ adapter (ชื่อคอลัมน์ CSV → check_run)
def _partial_copy(raw, cut_s):
    """ตัดจุดของกราฟจำลองที่ t < cut_s ทิ้ง (เหมือนเปิด/รีโหลดหน้าเว็บกลางรอบ) → bytes ของ CSV ใหม่"""
    lines = raw.decode('utf-8-sig').split('\r\n')
    keep = [lines[0]] + [ln for ln in lines[1:] if ln and float(ln.split(',')[0]) >= cut_s]
    return ('\ufeff' + '\r\n'.join(keep) + '\r\n').encode('utf-8')


def _scaled_copy(raw, k):
    """คูณ theta/omega ของกราฟจำลองด้วย k (จำลองมุมที่สเกลผิด/เครื่องหมายกลับ) → bytes ของ CSV ใหม่"""
    lines = raw.decode('utf-8-sig').split('\r\n')
    out = [lines[0]]
    for ln in lines[1:]:
        if not ln:
            continue
        c = ln.split(',')
        c[3] = '%.3f' % (float(c[3]) * k); c[4] = '%.2f' % (float(c[4]) * k)
        out.append(','.join(c))
    return ('\ufeff' + '\r\n'.join(out) + '\r\n').encode('utf-8')


def adapter_selftest():
    """ตัวจำลองเฟิร์มแวร์ (OFF) → แถวแบบตาราง runs (ชื่อคอลัมน์ CSV, ปัดทศนิยมแบบที่บอร์ดพิมพ์) → check_run ต้องไม่มีช่อง "ไม่ตรง"
    + กฎความสอดคล้องภายในแถวต้องผ่าน + กราฟที่ตัดต้นรอบทิ้ง (เริ่มกลางรอบ) ต้องไม่มีช่อง "ไม่ตรง"
    + kick_scale_fit ต้องได้ k ≈ 1 กับรอบไป-กลับ และจับสเกล 0.75 / เครื่องหมายกลับได้"""
    import gantry_data as gd
    n_bad = 0

    def board_row(row, kw):
        r = round_like_board(row)                                 # ปัดแบบที่ board/results.csv / JSON พิมพ์
        r.update(test=kw['test'], end_reason_name=row['end_reason'], hold_s=kw['hold'], timeout_s=kw['timeout'], mode=0,
                 cfg_spm=kw.get('spm', 160.0), end_reason=END_NAMES.index(row['end_reason']),
                 settle_type=['none', 'measured', 'estimated'].index(row['settle_type']),
                 dist_mm=0.0 if kw['test'] == 'damp' else 295.0, trips=0 if kw['test'] == 'damp' else kw.get('trips', 1),
                 soft_limit=0, swung=bool(kw['test'] == 'shuttle' and row['start_amp_deg'] >= SWING_GO_DEG))
        if kw['test'] != 'damp':
            r.update(end_A_mm=15.0, end_B_mm=310.0)
        return r
    for name, kw in SELFTEST_CASES:
        row, raw = _simulate(**kw)
        r = board_row(row, kw)
        variants = [('', raw, r)]
        if kw.get('stop_at') is None and not kw.get('drop_first') and kw.get('t0_row') is None:
            variants.append((' · กราฟเริ่มที่ 0.6 s', _partial_copy(raw, 0.6), r))
        if kw['test'] == 'shuttle':                               # ไม่มีคำสั่ง (ไม่รู้ A/B) → เดาปลายรางจากจุดจอด (infer_ends)
            r2 = {k: v for k, v in r.items() if k not in ('end_A_mm', 'end_B_mm')}
            variants.append((' · ไม่รู้ A/B (เดาจากกราฟ)', raw, r2))
        for tag, rb, r in variants:
            tr = gd.load_trace(io.BytesIO(rb))
            checks, info = check_run(tr, r)
            bad = [c for c in checks if c['ok'] is False]
            inv = [c for c in row_invariants(r) if not c['ok']] if not tag else []
            n_bad += len(bad) + len(inv)
            n_ok = sum(1 for c in checks if c['ok'] is True)
            print('[%s] adapter: %s%s (ตรง %d · เช็กไม่ได้ %d · ขอบล่างอย่างเดียว %d%s)' % (
                'PASS' if not bad and not inv else 'FAIL', name, tag, n_ok, sum(1 for c in checks if c['ok'] is None),
                sum(1 for c in checks if c.get('one_sided')), '' if tag else ' · กฎภายในแถว %d ข้อ' % len(row_invariants(r))))
            for c in bad:
                print('     %-22s board %s in [%s, %s]  <-- FAIL' % (c['field'], _f(c['board']), _f(c['lo']), _f(c['hi'])))
            for c in inv:
                print('     กฎ %s ไม่ผ่าน (%s)' % (c['check'], c['detail']))
        if kw['test'] == 'shuttle' and row['start_amp_deg'] < SWING_GO_DEG:      # kick check ใช้กับรอบที่ออกตัวจากนิ่ง
            for k_true in ((1.0, 0.75, -1.0) if name.startswith('shuttle OFF x1 from still') else (1.0,)):
                df = prepare(gd.load_trace(io.BytesIO(_scaled_copy(raw, k_true) if k_true != 1.0 else raw)))[0]
                Pf = _quiet(physics, df)
                fr = Pf['free'] or {}
                K = _quiet(kick_scale_fit, df, fr.get('wn') if fin(fr.get('wn')) else Pf['board_model']['w0'],
                           (fr.get('decay') or {}).get('lam', 0.0))
                okk = fin(K['k']) and abs(K['k'] - k_true) <= 0.03 * abs(k_true) and K['r2'] >= 0.95 and not K['why']
                n_bad += not okk
                print('     kick_scale_fit: k = %s (จริง %s) R² %s · λ %s (จริง %s) %s' % (
                    _f(K['k'], 3), _f(k_true, 2), _f(K['r2'], 4), _f(K['lam_fit'], 2), _f(kw['lam'], 2), 'ok' if okk else '<-- FAIL ' + K['why']))
    return n_bad == 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ok1 = _quiet(selftest, verbose='-v' in sys.argv)
    ok2 = _quiet(adapter_selftest)
    print('metrics self-test: %s' % ('ผ่านทั้งหมด' if ok1 and ok2 else 'ไม่ผ่าน'))
    sys.exit(0 if ok1 and ok2 else 1)
