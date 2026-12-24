# -*- coding: utf-8 -*-
"""quick_report.py — สร้าง results_quick/ (ผลฉบับอ่านเร็ว) จาก data/

    python analysis/quick_report.py                       ใช้ <repo>/data → เขียน <repo>/results_quick
    python analysis/quick_report.py --data-dir D --out O  เลือกโฟลเดอร์เอง
    python analysis/quick_report.py --selftest            ทดสอบตัวเอง

ต่างจาก make_report.py (results/ ฉบับเต็ม) ตรงที่:
  - ขึ้นข้อความเปรียบเทียบทันทีที่มี ปิดระบบ 1 รอบ + เปิดระบบ 1 รอบ (ไม่รอครบ 2-3 รอบ) แล้วบอกว่ามั่นใจได้แค่ไหน
  - ถ้ายังไม่มีคู่รุ่นเดียวกัน ยอมเทียบข้ามรุ่นเฟิร์มแวร์ให้ก่อน แต่ติดคำเตือนไว้ทุกครั้ง
  - แยกกลุ่มตามมุมเริ่มแกว่งด้วย (10° กับ 35° ไม่ถูกเอามาเฉลี่ยรวมกัน)
  - มีฝั่งเดียวก็ยังโชว์ตัวเลข + บอกว่าต้องทำอะไรเพิ่ม
ไม่มีเวลาที่รันฝังในไฟล์ · ข้อมูลเดิม + โค้ดเดิม = ไฟล์เดิม
"""
import argparse
import math
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gantry_data as gd  # noqa: E402
import make_report as mr  # noqa: E402
from make_report import ANGLE_SPAN, INK, INK2, OFF_C, ON_C, angle_groups, fin, js_fixed, js_num, plt  # noqa: E402

REPO = HERE.parent
NAN = float('nan')
ANGLE_WARN = 0.10         # มุมเริ่มเฉลี่ย ปิด/เปิด ต่างกันเกินนี้ = เตือน
SPREAD, SPREAD_MIN = 1.5, 0.5   # ค่าในฝั่งเดียวกันต่างกันเกิน 1.5 เท่า (และเกิน 0.5 หน่วย) = กระจายมาก
GOOD_N = 3                # ฝั่งละกี่รอบถึงเรียกว่า "ดี"
OPEN_N = 3                # โชว์กี่หัวข้อแรกแบบกางไว้ (ที่เหลือพับ แต่ยังอยู่ครบ)

KIND = {
    'still': dict(name='วิ่งไป-กลับ เริ่มจากนิ่ง', group='shuttle_still'),
    'swung': dict(name='วิ่งไป-กลับ ออกตัวตอนแกว่ง', group='shuttle_swung'),
    'damp': dict(name='แกว่งแล้วสั่งหยุดอยู่กับที่', group='damp'),
}
KIND_OF = {v['group']: k for k, v in KIND.items()}
SIDE = {0: 'ปิดระบบ', 1: 'เปิดระบบ'}
END_TXT = {'user_stop': 'กด STOP', 'soft_limit': 'รถแตะขอบราง', 'not_still': 'ลูกตุ้มไม่นิ่งก่อนเริ่ม',
           'limit_switch': 'ชนลิมิตสวิตช์'}


def end_txt(r):
    if bool(r['excluded']):
        return 'ถูกตัดออก: %s' % (r['exclude_reason'] or 'ไม่ระบุเหตุผล')
    e = r['end_reason_name']
    if e == 'sensor':                       # ปิดระบบไม่มีตัวกัน "แกว่งโตเอง" → เหลือสาเหตุเดียวคืออ่าน MPU ไม่ได้
        return ('เซนเซอร์: บอร์ดอ่านมุมจาก MPU ไม่ได้กลางรอบ' if r['mode'] == 0
                else 'เซนเซอร์: อ่าน MPU ไม่ได้ หรือแกว่งแรงขึ้นเองจนบอร์ดสั่งหยุด')
    return END_TXT.get(e, str(e or 'ไม่รู้สาเหตุ'))


# ================================================================== จัดกลุ่ม + จับคู่
def family(fw):
    return gd.family(fw) or 'ไม่ระบุรุ่น'          # Test_14 / Code_15 / Code_16 = Board1 ตัวเดียวกัน (ดู gd.SAME_FW)


def prepare(R):
    """รอบใหม่ทั้งหมด (ไม่เอา legacy) + คอลัมน์ที่ใช้จัดกลุ่ม"""
    if not len(R):
        return R.copy()
    N = R[(R['source_kind'] != 'legacy') & ~R['era'].isin(gd.LEGACY_ERAS)].copy()
    N['kind'] = N['test_group'].map(KIND_OF)
    N['fam'] = N['firmware_b1'].map(family)
    a0 = N['start_amp_deg'].where(N['start_amp_deg'] > 0)
    N['a0'] = np.where(N['kind'] == 'damp', N['max_swing_moving_deg'].where(a0.isna(), a0), a0)
    N.loc[N['kind'] == 'still', 'a0'] = np.nan
    return N


def _key(v):
    return None if v is None or v != v else float(v)


def make_groups(N):
    """→ list ของ dict: คู่เทียบ (pair) / ฝั่งเดียว (single) เรียงจากใหม่ไปเก่า"""
    out = []
    V = N[N['valid'] & N['kind'].notna()] if len(N) else N
    if not len(V):
        return out
    conds = {}
    cur = N.sort_values(['epoch', 'uid'], kind='mergesort').iloc[-1]['fam']      # รุ่นที่ใช้อยู่ตอนนี้ = รุ่นของรอบล่าสุด
    for i, r in V.iterrows():
        k = (r['kind'], _key(r['mass_g']), _key(r['rope_mm']), None if r['kind'] == 'damp' else _key(r['trips']), _key(r['thr_deg']))
        conds.setdefault(k, []).append(i)
    for k, idx in conds.items():
        g = V.loc[idx]
        parts = [g] if k[0] == 'still' else [g[np.array(angle_groups(list(g['a0']))) == j]
                                             for j in sorted(set(angle_groups(list(g['a0']))))]
        for p in parts:
            fams = sorted(set(p['fam']))
            full = [f for f in fams if set(p[p['fam'] == f]['mode']) >= {0, 1}]
            spare = p[~p['fam'].isin(full)] if full else p.iloc[0:0]
            sets = [(p[p['fam'] == f], False) for f in full] if full else [(p, len(fams) > 1)]
            for s, cross in sets:
                o, c = s[s['mode'] == 0], s[s['mode'] == 1]
                out.append(dict(kind=k[0], mass=k[1], rope=k[2], trips=k[3], thr=k[4], off=o, on=c, rows=s,
                                pair=bool(len(o) and len(c)), cross=bool(cross and len(o) and len(c)), spare=spare,
                                failed=failed_like(N, k, s), cur=cur, last=int(s['epoch'].max()) if s['epoch'].notna().any() else 0))
    out.sort(key=lambda d: (-d['last'], d['kind'], d['mass'] or 0, d['rope'] or 0))
    return out


def failed_like(N, k, s):
    """รอบเงื่อนไขเดียวกัน (มุมเริ่มใกล้กัน) ที่จบแบบเอามาเทียบไม่ได้"""
    f = N[~N['valid'] & (N['kind'] == k[0])]
    keep = []
    lo, hi = s['a0'].min(), s['a0'].max()
    for i, r in f.iterrows():
        same = (_key(r['mass_g']), _key(r['rope_mm']), None if k[0] == 'damp' else _key(r['trips']), _key(r['thr_deg'])) == k[1:]
        near = k[0] == 'still' or not (fin(lo) and fin(r['a0'])) or (hi / ANGLE_SPAN <= r['a0'] <= lo * ANGLE_SPAN)
        if same and near:
            keep.append(i)
    return f.loc[keep]


# ================================================================== ตัวเลข + ข้อความ
def rng(v, d=0, unit=''):
    v = [x for x in v if fin(x)]
    if not v:
        return '–'
    a, b = js_fixed(min(v), d), js_fixed(max(v), d)
    return (a if a == b else '%s–%s' % (a, b)) + unit


def cond_txt(g):
    t = '%s g · เชือก %s cm' % (js_num(g['mass']) if g['mass'] is not None else '?', js_num(g['rope'] / 10.0) if g['rope'] is not None else '?')
    if g['trips'] is not None:
        t += ' · %s รอบไป-กลับ' % js_num(g['trips'])
    if g['kind'] != 'still':
        t += ' · เริ่มแกว่ง %s' % rng(g['rows']['a0'], 0, '°')
    if g['thr'] is not None and g['thr'] != 1:
        t += ' · เกณฑ์นิ่ง %s°' % js_num(g['thr'])
    return t


def side_val(d, col, mode):
    """ค่าเฉลี่ยของฝั่งหนึ่ง → (ค่าเฉลี่ย, ค่ารายรอบ, เป็นค่าประมาณไหม)"""
    s = mr._sel(d, mode)
    v = [float(x) for x in s[col] if fin(x)]
    est = bool(len(s)) and bool((s['settle_type'].fillna(0).astype(int) == 2).any()) and mode != 'all'
    return (mr._mean(s, col) if v else NAN), v, est


def val_txt(m, est, unit):
    if not fin(m):
        return '–'
    d = 2 if unit == '°' or abs(m) < 10 else 1
    return ('~' if est else '') + js_fixed(m, d) + (unit if unit == '°' else ' ' + unit)


def ratio_txt(o, c, est=False):
    """เวลา ปิด/เปิด → 'เร็วขึ้น 6.6 เท่า' / 'พอ ๆ กัน' / 'ช้าลง 1.3 เท่า'"""
    if not (fin(o) and fin(c)) or c <= 0 or o <= 0:
        return ''
    r = o / c
    if 0.95 <= r <= 1.05:
        return 'พอ ๆ กัน'
    x = r if r > 1 else 1 / r
    return '%s %s%s เท่า' % ('เร็วขึ้น' if r > 1 else 'ช้าลง', '~' if est else '', js_fixed(x, 1 if x < 10 else 0))


def reduce_txt(o, c):
    if not (fin(o) and fin(c)) or o <= 0:
        return ''
    p = (o - c) / o * 100
    if abs(p) < 0.5:
        return 'พอ ๆ กัน'
    return ('ลดลง %s%%' if p > 0 else 'เพิ่มขึ้น %s%%') % js_fixed(abs(p), 0)


METRICS = {   # (คอลัมน์, วิธีเลือกแถว, คำนำหน้า, หน่วย, แบบเทียบ) · ตัวแรก = ค่าหลักของการทดลองนั้น
    'still': [('max_swing_moving_deg', 'all', 'แกว่งสูงสุดตอนวิ่ง', '°', 'reduce'),
              ('total_s', 'set', 'เวลารวมจนนิ่ง', 'วินาที', 'ratio')],
    'swung': [('still_at_s', 'sa', 'หยุดแกว่งที่', 'วินาที', 'ratio'),
              ('max_swing_after_deg', 'all', 'แกว่งค้างหลังจอด', '°', 'reduce')],
    'damp': [('settle_s', 'set', 'นิ่งใน', 'วินาที', 'ratio'),
             ('still_at_s', 'sa', 'นับเฉพาะลูกตุ้ม หยุดแกว่งใน', 'วินาที', 'ratio')],
}


def compare(g):
    out = []
    for col, mode, word, unit, how in METRICS[g['kind']]:
        o, vo, eo = side_val(g['off'], col, mode)
        c, vc, ec = side_val(g['on'], col, mode)
        cc = max(c, 0.1) if fin(c) and col == 'still_at_s' else c        # เหมือนหน้าเว็บ: กันหารด้วย 0
        out.append(dict(col=col, word=word, unit=unit, off=o, on=c, voff=vo, von=vc, est_off=eo, est_on=ec,
                        txt=ratio_txt(o, cc, eo or ec) if how == 'ratio' else reduce_txt(o, c)))
    return out


def spread(g):
    """ฝั่งที่ค่าหลักของแต่ละรอบต่างกันเกิน SPREAD เท่า (และเกิน SPREAD_MIN หน่วย) → [(ชื่อฝั่ง, ต่ำสุด, สูงสุด, หน่วย)]
    ค่าเฉลี่ยของฝั่งแบบนี้ขึ้นกับว่าบังเอิญได้รอบแบบไหนมากกว่ากัน → ต้องบอกเป็นช่วง"""
    m = compare(g)[0]
    return [(w, min(v), max(v), m['unit']) for w, v in ((SIDE[0], m['voff']), (SIDE[1], m['von']))
            if len(v) >= 2 and max(v) > SPREAD * min(v) and max(v) - min(v) > SPREAD_MIN]


def main_txt(g):
    """ผลต่างของค่าหลัก · ฝั่งปิดระบบกระจายมาก → บอกเป็นช่วงจากรอบต่ำสุดถึงสูงสุด แทนตัวเลขจากค่าเฉลี่ยตัวเดียว"""
    m = compare(g)[0]
    for side, lo, hi, _ in spread(g):
        if side == SIDE[0] and m['txt'].startswith('เร็วขึ้น') and fin(m['on']) and lo > max(m['on'], 0.1):
            c = max(m['on'], 0.1)
            return 'เร็วขึ้น %s–%s เท่า' % (js_fixed(lo / c, 1), js_fixed(hi / c, 1))
    return m['txt']


def level(g):
    n = min(len(g['off']), len(g['on']))
    return 'พอใช้' if n >= 2 and (n < GOOD_N or spread(g)) else 'ดี' if n >= GOOD_N else 'เบื้องต้น'


def level_why(g):
    lv = level(g)
    return 'ทำซ้ำครบแล้ว แต่ผลแต่ละรอบต่างกันมาก' if lv == 'พอใช้' and min(len(g['off']), len(g['on'])) >= GOOD_N else LEVEL_WHY[lv]


LEVEL_WHY = {'ดี': 'ทำซ้ำฝั่งละ %d รอบขึ้นไปแล้ว' % GOOD_N, 'พอใช้': 'ทำซ้ำแล้ว แต่ยังน้อย',
             'เบื้องต้น': 'มีฝั่งที่ทำแค่ 1 รอบ ดูแนวโน้มได้ แต่ยังไม่รู้ว่าทำซ้ำแล้วจะได้เท่าเดิมไหม'}


def warnings_of(g):
    w = []
    o, c = g['off'], g['on']
    if g['cross']:
        w.append('คนละรุ่นเฟิร์มแวร์: ปิดระบบใช้ %s · เปิดระบบใช้ %s → ใช้ดูแนวโน้มก่อน พอมีคู่รุ่นเดียวกันแล้วหน้านี้จะเปลี่ยนไปใช้คู่นั้นเอง'
                 % (', '.join(sorted(set(o['fam']))), ', '.join(sorted(set(c['fam'])))))
    if g['kind'] != 'still':
        a, b = mr._mean(o, 'a0'), mr._mean(c, 'a0')
        if fin(a) and fin(b) and abs(a - b) / max(a, b) > ANGLE_WARN:
            w.append('มุมเริ่มไม่เท่ากัน: ปิด %s° · เปิด %s° (ฝั่งที่เริ่มแรงกว่าใช้เวลานานกว่าอยู่แล้ว)' % (js_fixed(a, 1), js_fixed(b, 1)))
    for side, lo, hi, unit in spread(g):
        t = '%sแต่ละรอบได้ไม่เท่ากันมาก (%s–%s %s) → เวลาเอาไปใช้ให้บอกเป็นช่วง อย่าใช้ค่าเฉลี่ยตัวเดียว' % (side, js_fixed(lo, 1), js_fixed(hi, 1), unit)
        v = [float(x) for x in (o if side == SIDE[0] else c)['vmax_mms'] if fin(x)]
        if g['kind'] != 'damp' and v and max(v) - min(v) >= 1:
            t += ' · ความเร็วรถที่บอร์ดเลือกให้แต่ละรอบก็ไม่เท่ากัน (%s–%s mm/s)' % (js_fixed(min(v), 1), js_fixed(max(v), 1))
        w.append(t)
    if g['kind'] != 'damp':
        a, b = mr._mean(o, 'vmax_mms'), mr._mean(c, 'vmax_mms')
        if fin(a) and fin(b) and abs(a - b) / max(a, b) > 0.10:
            w.append('ความเร็วรถไม่เท่ากัน: ปิด %s · เปิด %s mm/s' % (js_fixed(a, 1), js_fixed(b, 1)))
        sy = set(x for x in list(o['sync']) + list(c['sync']) if x is not None and x == x)
        if len(sy) > 1:
            w.append('บางรอบเข้าจังหวะ บางรอบไม่เข้าจังหวะ')
    hs = sorted(set(float(x) for x in g['rows']['hold_s'] if fin(x)))
    if len(hs) > 1:
        w.append('ตั้งเวลาถือว่านิ่ง (hold) ไม่เท่ากัน: %s วินาที' % ', '.join(js_num(x) for x in hs))
    if any(m['est_off'] or m['est_on'] for m in compare(g)):
        w.append('ตัวเลขที่มี ~ คือค่าประมาณ เพราะหมดเวลาก่อนลูกตุ้มนิ่ง')
    return w


def todo(g):
    """ต้องทำอีกกี่รอบถึงจะครบฝั่งละ GOOD_N ด้วยเฟิร์มแวร์ที่ใช้อยู่ตอนนี้ (ข้อความสั้น) · ไม่ต้องทำแล้ว = ''"""
    if g['pair'] and not g['cross'] and g['cur'] not in set(g['rows']['fam']):
        return ''                                        # คู่ของรุ่นเก่าที่ครบสองฝั่งแล้ว ไม่ต้องกลับไปทำต่อ
    a, b = (max(0, GOOD_N - int((d['fam'] == g['cur']).sum())) for d in (g['off'], g['on']))
    if not a and not b:
        return ''
    return ' + '.join(x for x in ('ปิดระบบอีก %d รอบ' % a if a else '', 'เปิดระบบอีก %d รอบ' % b if b else '') if x) + ' (ใช้ %s ทั้งสองฝั่ง)' % g['cur']


# ================================================================== รูป
def load_theta(base, r):
    if not r['has_trace'] or not r['trace_path']:
        return None
    try:
        t = gd.load_trace(base / r['trace_path'])
    except Exception:                                    # noqa: BLE001 — ไฟล์กราฟเสียไม่ควรทำให้หน้าสรุปล้ม
        return None
    if not len(t):
        return None
    seg = t['segment'].value_counts().idxmax()
    t = t[(t['segment'] == seg) & t['theta_deg'].notna()]
    return t if len(t) >= 3 else None


def newest_with_trace(base, d):
    for _, r in d.sort_values(['epoch', 'uid'], ascending=False, kind='mergesort').iterrows():
        t = load_theta(base, r)
        if t is not None:
            return r, t
    return None


def fig_trace(base, items, title, thr, path):
    """items = [(ชื่อเส้น, สี, DataFrame กราฟ)] → รูปมุมแกว่งเทียบเวลา"""
    fig, ax = plt.subplots(figsize=(16, 6.4))
    if fin(thr):
        ax.axhspan(-thr, thr, color='#ececec', zorder=0, linewidth=0)
    for lab, col, t in items:
        ax.plot(t['t_s'], t['theta_deg'], color=col, linewidth=2.0, label=lab)
    ax.axhline(0, color=INK2, linewidth=1)
    ax.set_xlim(left=0)
    ax.set_xlabel('เวลา (วินาที)')
    ax.set_ylabel('มุมแกว่ง (°)')
    ax.set_title(title, loc='left')
    ax.legend(loc='upper right', frameon=True, facecolor='white', edgecolor='none', framealpha=0.9)
    if fin(thr):
        ax.text(0.995, 0.02, 'แถบเทา = ถือว่านิ่ง (±%s°)' % js_num(thr), transform=ax.transAxes, ha='right', va='bottom', color=INK2, fontsize=12)
    fig.tight_layout()
    mr.save(fig, path)


def fig_compare(pairs, path):
    """แท่งเทียบ ปิด/เปิด แยกช่องตามชนิดการทดลอง (หน่วยคนละแบบ เลยไม่ใช้แกนร่วมกัน)"""
    kinds = [k for k in KIND if any(g['kind'] == k and fin(compare(g)[0]['off']) and fin(compare(g)[0]['on']) for g in pairs)]
    if not kinds:
        return False
    rows = {k: [g for g in pairs if g['kind'] == k and fin(compare(g)[0]['off']) and fin(compare(g)[0]['on'])] for k in kinds}
    n = sum(len(v) for v in rows.values())
    fig, axs = plt.subplots(len(kinds), 1, figsize=(16, 1.6 + 1.25 * len(kinds) + 1.35 * n),
                            gridspec_kw=dict(height_ratios=[len(rows[k]) + 0.4 for k in kinds]), squeeze=False)
    for ax, k in zip(axs[:, 0], kinds):
        top, labs = 0, []
        for i, g in enumerate(rows[k]):
            m = compare(g)[0]
            for dy, v, pts, est, col in ((-0.2, m['off'], m['voff'], m['est_off'], OFF_C), (0.2, m['on'], m['von'], m['est_on'], ON_C)):
                ax.barh(i + dy, v, height=0.34, color=col, zorder=2)
                if len(pts) > 1:
                    ax.scatter(pts, [i + dy] * len(pts), s=46, color='white', edgecolor=INK, linewidth=1.4, zorder=3)
                end = max([v] + pts)
                ax.annotate(val_txt(v, est, m['unit']), (end, i + dy), xytext=(12, 0), textcoords='offset points', va='center', color=INK, fontsize=14)
                top = max(top, end)
            labs.append(cond_txt(g).replace(' · เริ่มแกว่ง', '\nเริ่มแกว่ง') + '\n' + main_txt(g) + (' *' if g['cross'] else ''))
        ax.set_yticks(range(len(labs)))
        ax.set_yticklabels(labs, color=INK)
        ax.set_ylim(len(labs) - 0.5, -0.5)
        ax.set_xlim(0, top * 1.14)
        ax.grid(False, axis='y')
        ax.set_title('%s — %s (%s) ยิ่งน้อยยิ่งดี' % (KIND[k]['name'], METRICS[k][0][2], METRICS[k][0][3]), loc='left')
    h = [mr.Line2D([], [], marker='s', linestyle='', markersize=12, color=OFF_C, label='ปิดระบบ'),
         mr.Line2D([], [], marker='s', linestyle='', markersize=12, color=ON_C, label='เปิดระบบ'),
         mr.Line2D([], [], marker='o', linestyle='', markersize=8, markerfacecolor='white', markeredgecolor=INK, label='ค่าของแต่ละรอบ')]
    if any(g['cross'] for v in rows.values() for g in v):
        h.append(mr.Line2D([], [], linestyle='', label='* คนละรุ่นเฟิร์มแวร์'))
    fig.legend(handles=h, loc='lower center', ncol=4, frameon=False)
    fig.tight_layout(rect=(0, 0.75 / fig.get_figheight(), 1, 1))
    mr.save(fig, path)
    return True


def graph_name(g, used):
    n = 'graph_%s_m%s_L%s' % (g['kind'], js_num(g['mass'] or 0), js_num(g['rope'] or 0))
    if g['trips'] is not None:
        n += '_x%s' % js_num(g['trips'])
    if g['kind'] != 'still' and fin(g['rows']['a0'].min()):
        n += '_a%s' % js_fixed(g['rows']['a0'].min(), 0)
    base, i = n, 2
    while n in used:
        n, i = '%s_%d' % (base, i), i + 1
    used.add(n)
    return n + '.png'


# ================================================================== หน้า README.md
def run_line(r):
    k = KIND.get(r['kind'], {}).get('name', r['test'] or '?')
    t = '%s · %s · %s g · เชือก %s cm' % (k, SIDE.get(int(r['mode']) if r['mode'] == r['mode'] else -1, '?'), js_num(r['mass_g']), js_num(r['rope_mm'] / 10.0))
    if fin(r['a0']):
        t += ' · เริ่มแกว่ง %s°' % js_fixed(r['a0'], 1)
    return t


def run_result(r):
    if not r['valid']:
        return 'ใช้เทียบไม่ได้ (%s)' % end_txt(r)
    est = '~' if r['settle_type'] == 2 else ''
    if r['kind'] == 'still':
        return 'แกว่งสูงสุด %s° · เวลารวมจนนิ่ง %s' % (js_fixed(r['max_swing_moving_deg'], 2), val_txt(r['total_s'], est, 'วินาที') if r['total_s'] >= 0 else '–')
    v = r['still_at_s'] if r['kind'] == 'swung' else r['settle_s']
    w = 'หยุดแกว่งที่' if r['kind'] == 'swung' else 'นิ่งใน'
    return '%s %s' % (w, val_txt(v, est, 'วินาที')) if fin(v) and v >= 0 else 'หมดเวลาก่อนนิ่ง'


def group_md(g, img):
    L = ['### %s' % KIND[g['kind']]['name'], '', '%s' % cond_txt(g), '']
    if g['pair']:
        for i, m in enumerate(compare(g)):
            if fin(m['off']) and fin(m['on']):
                m['txt'] = main_txt(g) if i == 0 else m['txt']
                t = '- %s: ปิดระบบ **%s** → เปิดระบบ **%s**' % (m['word'], val_txt(m['off'], m['est_off'], m['unit']), val_txt(m['on'], m['est_on'], m['unit']))
                L.append(t + (' = **%s**' % m['txt'] if m['txt'] else ''))
                if min(len(m['voff']), len(m['von'])) >= 2:
                    d = 2 if m['unit'] == '°' or max(m['voff']) < 10 else 1
                    L.append('  - แต่ละรอบได้: ปิด %s · เปิด %s %s' % (rng(m['voff'], d), rng(m['von'], 2), m['unit']))
            else:
                L.append('- %s: เทียบไม่ได้ เพราะฝั่ง%sหมดเวลาก่อนนิ่ง เลยไม่มีตัวเลข'
                         % (m['word'], 'ปิดระบบ' if not fin(m['off']) else 'เปิดระบบ'))
        lv = level(g)
        L.append('- จำนวนรอบ: ปิด %d · เปิด %d → ความมั่นใจ **%s** (%s)' % (len(g['off']), len(g['on']), lv, level_why(g)))
        L += ['- ⚠️ %s' % x for x in warnings_of(g)]
    else:
        md = 0 if len(g['off']) else 1
        d = g['off'] if md == 0 else g['on']
        for m in compare(g):
            v, est = (m['off'], m['est_off']) if md == 0 else (m['on'], m['est_on'])
            if fin(v):
                L.append('- %s: %s **%s** (%d รอบ)' % (m['word'], SIDE[md], val_txt(v, est, m['unit']), len(d)))
        L.append('- ยังเทียบไม่ได้ เพราะยังไม่มีรอบ**%s**ที่จบสมบูรณ์' % SIDE[1 - md])
    bad = g['failed'][~g['failed']['excluded']] if len(g['failed']) else g['failed']
    for _, r in bad.iterrows():
        L.append('- รอบ %s %s ไม่ได้นับ: %s' % (mr.local_txt(r['epoch']), SIDE.get(int(r['mode']), '?'), end_txt(r)))
    if len(g['spare']):
        L.append('- รอบของรุ่น %s อีก %d รอบไม่ได้เอามารวม เพราะมีคู่ที่เป็นรุ่นเดียวกันแล้ว' % (', '.join(sorted(set(g['spare']['fam']))), len(g['spare'])))
    if todo(g):
        L.append('- **ทำต่อถ้าอยากให้แน่นขึ้น:** %s' % todo(g))
    L.append('')
    if img:
        L += ['![กราฟมุมแกว่ง](figures/%s)' % img, '']
    return L


def readme(N, groups, imgs, has_cmp, problems):
    L = ['# ผลล่าสุดแบบอ่านเร็ว', '',
         'หน้านี้อัปเดตเองทุกครั้งที่ส่งผลขึ้น GitHub แม้จะเพิ่งทดลองไปรอบเดียว · อยากได้สถิติเต็มสำหรับใส่เล่ม ดูที่ [results/REPORT.md](../results/REPORT.md)', '']
    L += ['> ⚠️ %s' % p for p in problems] + ([''] if problems else [])
    if not len(N):
        return '\n'.join(L + ['ยังไม่มีผลการทดลอง', ''])
    last = N.sort_values(['epoch', 'uid'], kind='mergesort').iloc[-1]
    L += ['**รอบล่าสุด:** %s · %s → **%s**' % (mr.local_txt(last['epoch']), run_line(last), run_result(last)), '']
    pairs, single = [g for g in groups if g['pair']], [g for g in groups if not g['pair']]
    L += ['## เปิดระบบแล้วดีขึ้นแค่ไหน', '']
    if pairs:
        rows = []
        for g in pairs:
            m = compare(g)[0]
            cell = ['%s %s' % (m['word'], val_txt(v, e, m['unit'])) if fin(v) else 'หมดเวลาก่อนนิ่ง'
                    for v, e in ((m['off'], m['est_off']), (m['on'], m['est_on']))]
            for side, lo, hi, unit in spread(g):         # กระจายมาก → โชว์ช่วงคู่กับค่าเฉลี่ย
                cell[0 if side == SIDE[0] else 1] += '<br>(แต่ละรอบ %s–%s)' % (js_fixed(lo, 1), js_fixed(hi, 1))
            rows.append(['%s<br>%s' % (KIND[g['kind']]['name'], cond_txt(g)), cell[0], cell[1],
                         '**%s**%s' % (main_txt(g) or 'เทียบไม่ได้', ' *' if g['cross'] else ''),
                         '%d / %d' % (len(g['off']), len(g['on'])), level(g)])
        L += mr.md_table(['การทดลอง', 'ปิดระบบ', 'เปิดระบบ', 'ผลต่าง', 'รอบ ปิด/เปิด', 'ความมั่นใจ'], rows) + ['']
        if any(g['cross'] for g in pairs):
            L += ['\\* ปิดกับเปิดใช้เฟิร์มแวร์คนละรุ่น ดูแนวโน้มได้ แต่อย่าเพิ่งใส่เล่ม', '']
        if has_cmp:
            L += ['![เทียบปิดระบบกับเปิดระบบ](figures/compare.png)', '']
    else:
        L += ['ยังไม่มีคู่ให้เทียบ ต้องมีอย่างน้อย ปิดระบบ 1 รอบ + เปิดระบบ 1 รอบ ที่ใช้ก้อน เชือก และแบบทดลองเดียวกัน', '']
    if single:
        L += ['## ยังขาดอีกฝั่ง', '']
        for g in single:
            md = 0 if len(g['off']) else 1
            old = set(g['rows']['fam']) - {g['cur']}
            L.append('- %s · %s: มีแค่%s %d รอบ → ทำ**%s**เพิ่ม 1 รอบก็เริ่มเทียบได้%s'
                     % (KIND[g['kind']]['name'], cond_txt(g), SIDE[md], len(g['rows']), SIDE[1 - md],
                        ' (รอบที่มีอยู่เป็นของ %s ถ้าอยากได้คู่รุ่นเดียวกัน ให้ทำ%sด้วย %s ใหม่อีก 1 รอบ)' % (', '.join(sorted(old)), SIDE[md], g['cur'])
                        if old and g['cur'] not in set(g['rows']['fam']) else ''))
        L.append('')
    L += ['## รายละเอียดทีละการทดลอง (ใหม่สุดอยู่บน)', '']
    for i, g in enumerate(groups):
        if i == OPEN_N:
            L += ['<details><summary><b>ดูการทดลองที่เก่ากว่านี้อีก %d แบบ</b></summary>' % (len(groups) - OPEN_N), '']
        L += group_md(g, imgs.get(i))
    if len(groups) > OPEN_N:
        L += ['</details>', '']
    if not groups:
        L += ['ยังไม่มีรอบที่จบสมบูรณ์', '']
    L += ['## ทุกรอบที่เก็บมา', '', '<details><summary>กดดูตาราง %d รอบ</summary>' % len(N), '']
    rows = [[mr.local_txt(r['epoch']), run_line(r), run_result(r), r['firmware_b1'] or 'ไม่ระบุ']
            for _, r in N.sort_values(['epoch', 'uid'], ascending=False, kind='mergesort').iterrows()]
    L += mr.md_table(['เวลา', 'รอบ', 'ผล', 'เฟิร์มแวร์'], rows) + ['', '</details>', '']
    L += ['## อ่านยังไง', '',
          '- **นิ่งใน** (แบบสั่งหยุดอยู่กับที่) = ลูกตุ้มแกว่งไม่ถึงเกณฑ์ **และ** รถเกือบหยุดแล้วด้วย เลขนี้เลยมากกว่าตอนที่เส้นในกราฟเรียบ',
          '- **ความมั่นใจ:** เบื้องต้น = มีฝั่งที่ทำแค่ 1 รอบ · พอใช้ = ฝั่งละ 2 รอบ หรือครบแล้วแต่ผลแต่ละรอบต่างกันเกิน %s เท่า · ดี = ฝั่งละ %d รอบขึ้นไป' % (js_num(SPREAD), GOOD_N),
          '- รอบที่มุมเริ่มแกว่งต่างกันเกิน 20% แยกเป็นคนละหัวข้อ ไม่เอามาเฉลี่ยรวมกัน',
          '- Test_14, Code_15, Code_16 นับเป็นรุ่นเดียวกัน เพราะโค้ดบอร์ดคุมมอเตอร์เหมือนกันทุกบรรทัด',
          '- ตารางเปิดใน Excel: [summary.csv](summary.csv) · ไฟล์ในโฟลเดอร์นี้สร้างอัตโนมัติจาก `data/` ห้ามแก้มือ', '']
    return '\n'.join(L)


def summary_rows(groups):
    out = []
    for g in groups:
        for i, m in enumerate(compare(g)):
            out.append({'การทดลอง': KIND[g['kind']]['name'], 'มวล_g': g['mass'], 'เชือก_cm': g['rope'] / 10.0 if g['rope'] is not None else None,
                        'จำนวนไปกลับ': g['trips'], 'เกณฑ์นิ่ง_deg': g['thr'], 'มุมเริ่ม_deg': rng(g['rows']['a0'], 1), 'ค่าที่วัด': m['word'], 'หน่วย': m['unit'],
                        'ปิดระบบ': round(m['off'], 3) if fin(m['off']) else None, 'เปิดระบบ': round(m['on'], 3) if fin(m['on']) else None,
                        'ผลต่าง': main_txt(g) if i == 0 else m['txt'], 'รอบปิด': len(g['off']), 'รอบเปิด': len(g['on']), 'ความมั่นใจ': level(g) if g['pair'] else 'ยังไม่มีคู่',
                        'คนละรุ่นเฟิร์มแวร์': 'ใช่' if g['cross'] else '', 'รอบล่าสุด': mr.local_txt(g['last'])})
    return out


SUM_COLS = ['การทดลอง', 'มวล_g', 'เชือก_cm', 'จำนวนไปกลับ', 'เกณฑ์นิ่ง_deg', 'มุมเริ่ม_deg', 'ค่าที่วัด', 'หน่วย', 'ปิดระบบ', 'เปิดระบบ', 'ผลต่าง',
            'รอบปิด', 'รอบเปิด', 'ความมั่นใจ', 'คนละรุ่นเฟิร์มแวร์', 'รอบล่าสุด']


def build_into(data_dir, tmp, include_demo=False):
    (tmp / 'figures').mkdir(parents=True, exist_ok=True)
    mr.setup_fonts()
    ds = gd.load_all(data_dir, include_demo=include_demo)
    base = Path(data_dir).parent
    N = prepare(ds.runs)
    groups = make_groups(N)
    problems = ['ไม่ได้ใช้รายการตัดรอบออก: %s' % ds.exclusions_problem] if ds.exclusions_problem else []
    if include_demo:
        problems.append('**รวมข้อมูลจำลอง (demo) ห้ามเอาตัวเลขไปใช้**')
    imgs, used = {}, set()
    for i, g in enumerate(groups):
        items = []
        for d, lab, col in ((g['off'], 'ปิดระบบ', OFF_C), (g['on'], 'เปิดระบบ', ON_C)):
            p = newest_with_trace(base, d) if len(d) else None
            if p:
                items.append(('%s (%s)' % (lab, mr.local_txt(p[0]['epoch'])), col, p[1]))
        if not items:
            continue
        name = graph_name(g, used)
        try:
            fig_trace(base, items, '%s · %s' % (KIND[g['kind']]['name'], cond_txt(g)), g['thr'] if g['thr'] is not None else NAN, tmp / 'figures' / name)
            imgs[i] = name
        except Exception as e:                           # noqa: BLE001 — รูปเสีย 1 รูปไม่ควรทำให้ข้อความหาย
            plt.close('all')
            problems.append('สร้างรูป %s ไม่ได้ (%s)' % (name, type(e).__name__))
    has_cmp = False
    try:
        has_cmp = fig_compare([g for g in groups if g['pair']], tmp / 'figures' / 'compare.png')
    except Exception as e:                               # noqa: BLE001
        plt.close('all')
        problems.append('สร้างรูป compare.png ไม่ได้ (%s)' % type(e).__name__)
    (tmp / 'README.md').write_text(readme(N, groups, imgs, has_cmp, problems), encoding='utf-8', newline='\n')
    pd.DataFrame(summary_rows(groups), columns=SUM_COLS).to_csv(tmp / 'summary.csv', index=False, encoding='utf-8-sig', lineterminator='\r\n')
    return N, groups


def build(data_dir, out_dir, include_demo=False):
    """สร้างในโฟลเดอร์ชั่วคราวให้เสร็จก่อน แล้วค่อยก๊อปทับ → ล้มกลางทางผลเดิมยังอยู่ครบ"""
    out_dir = Path(out_dir)
    tmp = Path(tempfile.mkdtemp(prefix='gantry_quick_'))
    try:
        res = build_into(Path(data_dir), tmp, include_demo)
        new = sorted(p.relative_to(tmp) for p in tmp.rglob('*') if p.is_file())
        for p in new:                                    # เช็กก่อนว่าเขียนทับได้ครบ (Windows: ไฟล์ที่ Excel เปิดค้างเขียนไม่ได้)
            if (out_dir / p).exists():
                with open(out_dir / p, 'r+b'):
                    pass
        for p in new:
            (out_dir / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(tmp / p, out_dir / p)
        for old in sorted((out_dir / 'figures').glob('*.png')):
            if old.relative_to(out_dir) not in new:
                old.unlink()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return res


# ================================================================== ทดสอบตัวเอง
def _fake(rows):
    """rows = (epoch, group, mode, fw, a0, settle, still_at, end)"""
    out = []
    for i, (ep, grp, mode, fw, a0, st, sa, end) in enumerate(rows):
        r = {c: None for c in gd.FRAME_COLS}
        r.update(uid='%d_%d' % (ep, i), source_kind='run_json', era='final', firmware_b1=fw, epoch=ep, run_id=i, mode=mode, test_group=grp,
                 test='damp' if grp == 'damp' else 'shuttle', mass_g=100, rope_mm=150, trips=0 if grp == 'damp' else 1, vmax_mms=58, thr_deg=1,
                 hold_s=1, max_swing_moving_deg=a0, max_swing_after_deg=1, settle_s=st, settle_type=1 if st >= 0 else 0, total_s=st,
                 start_amp_deg=a0, still_at_s=sa, end_reason=0 if end == 'ok' else 4, end_reason_name=end, valid=end == 'ok', excluded=False,
                 has_trace=False)
        out.append(r)
    return prepare(gd._to_frame(out))


def selftest():
    def ok(name, cond):
        if not cond:
            raise AssertionError(name)
        print('  ผ่าน · %s' % name)
    ok('แยกกลุ่มมุมเริ่ม', angle_groups([10.1, 35.4, 10.2, 30.2, 30.3, NAN]) == [0, 1, 0, 1, 1, -1])
    g = make_groups(_fake([(100, 'damp', 0, 'Code_16', 10, 12, 12, 'ok'), (200, 'damp', 1, 'Test_14', 10, 1, 1, 'ok')]))
    ok('1 ปิด + 1 เปิด = เทียบได้ และ Test_14 นับเป็นรุ่นเดียวกับ Code_16', len(g) == 1 and g[0]['pair'] and not g[0]['cross'])
    ok('ข้อความเร็วขึ้น', compare(g[0])[0]['txt'] == 'เร็วขึ้น 12 เท่า' and level(g[0]) == 'เบื้องต้น')
    g = make_groups(_fake([(100, 'damp', 0, 'Code_16', 35, 23, 23, 'ok'), (200, 'damp', 1, 'Code_17', 30, 4, 2, 'ok')]))
    ok('ข้ามรุ่น = เทียบได้แต่ติดคำเตือน', len(g) == 1 and g[0]['pair'] and g[0]['cross'] and len(warnings_of(g[0])) == 2)
    ok('บอกจำนวนรอบที่เหลือตามรุ่นที่ใช้อยู่ล่าสุด', todo(g[0]) == 'ปิดระบบอีก 3 รอบ + เปิดระบบอีก 2 รอบ (ใช้ Code_17 ทั้งสองฝั่ง)')
    g = make_groups(_fake([(100, 'damp', 0, 'Code_16', 30, 23, 23, 'ok'), (150, 'damp', 1, 'Code_16', 30, 5, 5, 'ok'),
                           (200, 'damp', 1, 'Code_17', 30, 4, 2, 'ok')]))
    ok('มีคู่รุ่นเดียวกันแล้ว ไม่เอารุ่นอื่นมาปน', len(g) == 1 and not g[0]['cross'] and compare(g[0])[0]['on'] == 5 and len(g[0]['spare']) == 1)
    g = make_groups(_fake([(100, 'shuttle_swung', 0, 'Code_16', 35, -1, -1, 'sensor'), (200, 'shuttle_swung', 1, 'Code_17', 30, 0, 2.1, 'ok')]))
    ok('รอบเซนเซอร์ไม่ถูกเอามาเทียบ แต่ถูกบอกไว้', len(g) == 1 and not g[0]['pair'] and len(g[0]['failed']) == 1)
    g = make_groups(_fake([(100, 'damp', 0, 'Code_16', 10, 12, 12, 'ok'), (200, 'damp', 1, 'Code_16', 35, 4, 2, 'ok')]))
    ok('มุมเริ่มต่างกันมาก ไม่จับคู่กัน', len(g) == 2 and not any(x['pair'] for x in g))
    g = make_groups(_fake([(i, 'shuttle_swung', m, 'Code_16', 15, 0, sa, 'ok') for i, (m, sa) in
                           enumerate([(0, 8.5), (0, 17), (0, 8.6), (1, 1.3), (1, 1.3), (1, 1.3)], 100)]))
    ok('ค่ากระจายมาก = ไม่ให้ระดับดี และบอกเป็นช่วง', len(g) == 1 and level(g[0]) == 'พอใช้' and any('8.5–17.0' in x for x in warnings_of(g[0])))
    g = make_groups(_fake([(i, 'damp', m, 'Code_16', 10, sa, sa, 'ok') for i, (m, sa) in
                           enumerate([(0, 12), (0, 12.3), (0, 12.1), (1, 0.7), (1, 1.1), (1, 0.9)], 100)]))
    ok('ค่าเล็ก ๆ ต่างกันนิดเดียวไม่นับว่ากระจาย', level(g[0]) == 'ดี' and not spread(g[0]))
    ok('แย่ลงก็บอกตรง ๆ', ratio_txt(2, 4) == 'ช้าลง 2.0 เท่า' and reduce_txt(2, 3) == 'เพิ่มขึ้น 50%' and ratio_txt(10, 10.2) == 'พอ ๆ กัน')
    ok('ไม่มีข้อมูลเลยก็ไม่ล้ม', make_groups(prepare(gd._to_frame([]))) == [] and 'ยังไม่มีผล' in readme(prepare(gd._to_frame([])), [], {}, False, []))
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'data').mkdir()
        build(Path(d) / 'data', Path(d) / 'out')
        ok('โฟลเดอร์ข้อมูลว่างก็สร้างหน้าได้', (Path(d) / 'out' / 'README.md').exists())
    print('quick_report: ผ่านทุกข้อ')


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description='สร้าง results_quick/ (ผลฉบับอ่านเร็ว) จาก data/')
    ap.add_argument('--data-dir', default=str(REPO / 'data'))
    ap.add_argument('--out', default=str(REPO / 'results_quick'))
    ap.add_argument('--include-demo', action='store_true', help='รวมข้อมูลจำลองจากโหมด demo (ทดสอบเท่านั้น)')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        return 0
    try:
        N, groups = build(a.data_dir, a.out, a.include_demo)
    except PermissionError as e:
        print('[!] เขียนไฟล์ผลลัพธ์ไม่ได้ (เปิดค้างใน Excel อยู่?): %s' % e.filename)
        return 1
    print('ผลฉบับเร็ว: %s · %d รอบ · เทียบได้ %d แบบ · ยังขาดอีกฝั่ง %d แบบ'
          % (Path(a.out) / 'README.md', len(N), sum(g['pair'] for g in groups), sum(not g['pair'] for g in groups)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
