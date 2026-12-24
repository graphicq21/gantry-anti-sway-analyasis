# -*- coding: utf-8 -*-
"""make_report.py — สร้าง results/ ทั้งหมดจาก data/  (จุดเริ่มต้นเดียวของการวิเคราะห์)

    python analysis/make_report.py                      ใช้ <repo>/data → เขียน <repo>/results
    python analysis/make_report.py --data-dir D --out O  เลือกโฟลเดอร์เอง
    python analysis/make_report.py --include-demo        รวมข้อมูลจำลองจากโหมด demo (ทดสอบเท่านั้น)

ผลลัพธ์ (เขียนใหม่ทั้งหมดทุกครั้ง · ไม่มีเวลาที่รันฝังในไฟล์ · ไม่มีการสุ่ม
→ ข้อมูลเดิม + โค้ดเดิม + เวอร์ชันไลบรารีเดิม = ไฟล์เดิมทุกไบต์ · เวอร์ชันที่ใช้พิมพ์ไว้ที่หัว REPORT):
    results/REPORT.md          รายงานภาษาไทย (เปิดบน GitHub ได้เลย)
    results/tables/*.csv       ตาราง UTF-8 มี BOM (เปิดด้วย Excel แล้วภาษาไทยไม่เพี้ยน)
    results/figures/*.png      รูป 1600×900 พื้นขาว ใช้ใส่เล่มได้
ไม่มีข้อมูลเลยก็รันได้ (รายงานจะบอกว่าขาดอะไร) · สร้างทุกอย่างในโฟลเดอร์ชั่วคราวก่อน แล้วย้ายเข้า --out ตอนสำเร็จเท่านั้น
(ล้มกลางทาง = ผลเดิมอยู่ครบ · ไฟล์ผลลัพธ์ที่เปิดค้างใน Excel = หยุดก่อนแตะไฟล์ไหน แล้วออกด้วยรหัส 1)
"""
import argparse
import hashlib
import math
import os
import platform
import re
import shutil
import sys
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gantry_data as gd  # noqa: E402
import metrics as mt  # noqa: E402
import stats as sx  # noqa: E402

REPO = HERE.parent
NAN = float('nan')
OFF_C, ON_C = '#257de0', '#f47230'            # ชุดสีมาตรฐาน slot 1–2 (ผ่านเช็กตาบอดสีแล้ว)
MASS_C = {100: '#257de0', 200: '#f47230', 500: '#00b894'}
INK, INK2, GRID = '#191919', '#666666', '#e5e5e5'
FONT_OK = False

KINDS = {
    'still': dict(group='shuttle_still', keys=('mass_g', 'rope_mm', 'trips'),
                  title='วิ่งไป-กลับ เริ่มจากลูกตุ้มนิ่ง',
                  metrics=[('max_swing_moving_deg', 'แกว่งสูงสุดตอนวิ่ง θmax', '°', 'all', 'main'),
                           ('max_swing_after_deg', 'แกว่งค้างหลังจอด', '°', 'all', 'main'),
                           ('settle_s', 'เวลารอนิ่งหลังจอด', 's', 'set', 'main'),
                           ('total_s', 'เวลารวม ออกตัว→นิ่ง', 's', 'set', 'main')]),
    'swung': dict(group='shuttle_swung', keys=('mass_g', 'rope_mm', 'trips'),
                  title='วิ่งไป-กลับ ออกตัวทั้งที่ลูกตุ้มแกว่งอยู่',
                  metrics=[('still_at_s', 'หยุดแกว่งที่ (นับจากออกตัว)', 's', 'sa', 'main'),
                           ('start_amp_deg', 'แกว่งตอนออกตัว (เช็กว่าเริ่มพอ ๆ กัน)', '°', 'all', 'balance'),
                           ('max_swing_after_deg', 'แกว่งค้างหลังจอด', '°', 'all', 'main'),
                           ('total_s', 'เวลารวม ออกตัว→นิ่ง', 's', 'set', 'main')]),
    'damp': dict(group='damp', keys=('mass_g', 'rope_mm'),
                 title='แกว่งก่อน แล้วสั่งหยุดอยู่กับที่',
                 metrics=[('settle_s', 'เวลาจนนิ่ง (นับจากสั่ง)', 's', 'set', 'main'),
                          ('max_swing_moving_deg', 'มุมตอนเริ่ม (เช็กว่าเริ่มพอ ๆ กัน)', '°', 'all', 'balance'),
                          ('overshoot_mm', 'รถออกห่างจุดเดิมไกลสุด (ดูฝั่ง ON)', 'mm', 'all', 'desc')]),
}
RATIO_METRICS = {'settle_s', 'total_s', 'still_at_s'}


# ================================================================== formatting
def fin(v):
    return sx.finite(v)


def js_fixed(v, d=1):
    """เหมือน Number(v).toFixed(d) ของ JavaScript (ปัดครึ่งขึ้นจากค่าฐานสองจริง) · ไม่มีค่า = '–'"""
    if v is None:
        return '–'
    try:
        f = float(v)
    except (TypeError, ValueError):
        return '–'
    if not math.isfinite(f):
        return '–'
    if f == 0:
        f = 0.0
    q = Decimal(f).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)
    return format(q, 'f')


def js_num(x):
    """เหมือน `${x}` ของ JavaScript สำหรับตัวเลขทั่วไป (500 → '500', 20.5 → '20.5')"""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x)
    if not math.isfinite(f):
        return '–'
    return str(int(f)) if f == int(f) else repr(f)


def fnum(v, d=2):
    return js_fixed(v, d)


def fmt_p(p):
    if not fin(p):
        return '–'
    return '<0.001' if p < 0.001 else js_fixed(p, 3)


def dec_for(unit, v=None):
    if unit == '°':
        return 2
    if unit == 'mm':
        return 1
    if unit == 's':
        return 1 if fin(v) and abs(v) >= 10 else 2
    return 2


def md_table(head, rows, align=None):
    def esc(c):
        return str(c).replace('|', '\\|').replace('\n', ' ')
    out = ['| ' + ' | '.join(esc(h) for h in head) + ' |']
    al = align or ['---'] * len(head)
    out.append('| ' + ' | '.join(al) + ' |')
    for r in rows:
        out.append('| ' + ' | '.join(esc(c) for c in r) + ' |')
    return out


def cond_label(key, keys):
    parts = []
    for k, v in zip(keys, key):
        if k == 'mass_g':
            parts.append('%s g' % js_num(v))
        elif k == 'rope_mm':
            parts.append('%s cm' % js_num(v / 10.0))
        elif k == 'trips':
            parts.append('×%s' % js_num(v))
        elif k == 'fw':
            parts.append(str(v))
        elif k == 'a0_grp':
            parts.append('เริ่ม %s' % v if v else 'เริ่ม ?')
        elif k == 'thr_deg':
            parts.append('thr %s°' % js_num(v) if fin(v) else 'thr ?')
        elif k == 'hold_s':
            parts.append('hold %s s' % js_num(v) if fin(v) else 'hold ?')
        elif k == 'sync':
            parts.append({True: 'เข้าจังหวะ', False: 'ไม่เข้าจังหวะ'}.get(v, 'จังหวะ ?'))
    return ' · '.join(parts)


def ep_range(df):
    e = df['epoch'].dropna()
    e = e[e > 0]
    return (local_txt(e.min()), local_txt(e.max())) if len(e) else ('–', '–')


def local_txt(ep):
    try:
        ep = int(ep)
    except (TypeError, ValueError):
        return '–'
    if ep <= 0:
        return '–'
    return gd.datetime.fromtimestamp(ep, gd.TZ).strftime('%Y-%m-%d %H:%M')


# ================================================================== web-identical summaries
def _rows_for(df, kind):
    g = df[df['test_group'] == KINDS[kind]['group']]
    return g


def _sel(sub, mode):
    """เลือกค่าแบบเดียวกับหน้าเว็บ: all = ทุกแถว, set = settle_type ≠ 0, sa = still_at ≥ 0"""
    if mode == 'set':
        return sub[sub['settle_type'].fillna(0).astype(int) != 0]
    if mode == 'sa':
        return sub[sub['still_at_s'] >= 0]
    return sub


def _est(sub):
    s = sub['settle_type'].fillna(0).astype(int)
    return bool(((s == 2) | (s == 0)).any())


def _mean(sub, col):
    """ค่าเฉลี่ยแบบเดียวกับ avg() ของหน้าเว็บ: บวกซ้าย→ขวาตามลำดับแถวในบอร์ด (= ลำดับเวลา epoch) ไม่ใช่ np.mean (pairwise)"""
    return sx.lr_mean(sx.clean(sub[col]))


def _kv(v):
    """ค่าที่ใช้เป็น key จัดกลุ่ม (NaN/None → None) เทียบกันได้และเรียงได้"""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    return str(v)


def _sortkey(k):
    return tuple((0, '') if x is None else (1, re.sub(r'^\d+', lambda m: m.group().zfill(4), str(x))) if isinstance(x, str) else (2, float(x)) for x in k)


def _match(d, keys, key):
    m = np.ones(len(d), bool)
    for k, v in zip(keys, key):
        col = d[k].map(_kv).to_numpy(dtype=object)
        m &= np.array([c == v for c in col], dtype=bool)
    return m


ANGLE_SPAN = 1.2          # มุมเริ่มในกลุ่มเดียวกันต่างกันได้ไม่เกิน 20% ของมุมที่เล็กสุด


def angle_groups(a):
    """มุมเริ่ม (list) → หมายเลขกลุ่ม: เรียงจากน้อยไปมาก ขึ้นกลุ่มใหม่เมื่อเกิน ANGLE_SPAN เท่าของตัวแรกในกลุ่ม · ไม่รู้มุม = -1"""
    order = sorted((v, i) for i, v in enumerate(a) if fin(v))
    out, g, first = [-1] * len(a), -1, None
    for v, i in order:
        if first is None or v > first * ANGLE_SPAN + 1e-9:
            g, first = g + 1, v
        out[i] = g
    return out


def add_angle_groups(M):
    """คอลัมน์ a0_grp = ช่วงมุมเริ่มของกลุ่ม เช่น "10°", "30–35°" (เฉพาะแบบที่เริ่มตอนแกว่ง) — เวลาหยุดแกว่งขึ้นกับมุมเริ่มมาก
    เริ่ม 10° กับ 30° เอามาเฉลี่ย/ทดสอบรวมกันไม่ได้ · กลุ่มคิดในเงื่อนไขเดียวกัน (มวล·เชือก·รอบ) รวมทั้ง OFF และ ON"""
    M['a0_grp'] = None
    if not len(M):
        return M
    lab = pd.Series([None] * len(M), index=M.index, dtype=object)
    for kind, col in (('swung', 'start_amp_deg'), ('damp', 'max_swing_moving_deg')):
        d = M[M['test_group'] == KINDS[kind]['group']]
        for _, g in d.groupby([d[k].map(_kv).astype(str) for k in KINDS[kind]['keys']], sort=True):
            a = [float(v) for v in g[col]]
            n = angle_groups(a)
            for j in set(n):
                idx = [i for i, x in zip(g.index, n) if x == j]
                if j >= 0:
                    v = [round(a[i]) for i, x in enumerate(n) if x == j]
                    t = '%d°' % min(v) if min(v) == max(v) else '%d–%d°' % (min(v), max(v))
                    for i in idx:
                        lab[i] = t
    M['a0_grp'] = lab
    return M


def group_keys(df, kind, fw_split, by_thr=False, split_settings=False):
    """keys = มวล·เชือก(·รอบ) แบบหน้าเว็บ (+ เฟิร์มแวร์) · by_thr = แยกตาม thr เสมอ (ตารางข้อมูลเก่า) ·
    split_settings = แยกตาม มุมเริ่ม / thr / hold / การเข้าจังหวะ (sync) เฉพาะเมื่อข้อมูลชนิดนี้มีมากกว่า 1 ค่า (ตารางสถิติ + หัวข้อ 0)
    เพราะเวลานิ่งขึ้นกับ thr/hold และ sync จงใจให้ OFF แกว่งแรงสุด → เอามาเฉลี่ย/ทดสอบรวมกันไม่ได้"""
    keys = list(KINDS[kind]['keys'])
    if fw_split:
        keys = ['fw'] + keys
    if by_thr:
        keys = keys + ['thr_deg']
    if split_settings and len(df):
        extra = (['a0_grp'] if kind != 'still' else []) + ['thr_deg', 'hold_s'] + (['sync'] if kind != 'damp' else [])
        for k in extra:
            if k in df.columns and k not in keys and len(set(df[k].map(_kv))) > 1:
                keys.append(k)
    if not len(df):
        return keys, []
    tup = [tuple(_kv(v) for v in row) for row in df[keys].itertuples(index=False, name=None)]
    uniq = sorted(set(tup), key=_sortkey)
    return keys, uniq


def _rng(vals, dec):
    vals = sorted(set(vals))
    if not vals:
        return '–'
    return js_fixed(vals[0], dec) if len(vals) == 1 else '%s–%s' % (js_fixed(vals[0], dec), js_fixed(vals[-1], dec))


def mix_notes(o, c, kind):
    """ค่าตั้งที่ปนกันในกลุ่มเดียว (ทั้งในฝั่งเดียวกันหรือระหว่าง OFF/ON) → list ข้อความเตือนสั้น ๆ
    v/a = ค่าที่บอร์ดใช้จริงในแถวผล (damp = เพดาน vCap / a_limit) · dwell/timeout จากคำสั่งตอนเริ่มรอบ · sync จากบิตใน JSON"""
    g = pd.concat([o, c])
    out = []
    specs = [('vmax_mms', 'v' if kind != 'damp' else 'เพดาน v', 'mm/s', 1, lambda lo, hi: hi - lo > max(0.5, 0.01 * abs(hi))),
             ('amax_mms2', 'a' if kind != 'damp' else 'เพดาน a', 'mm/s²', 0, lambda lo, hi: hi - lo > 0.5)]
    if kind != 'damp':
        specs.append(('cmd_dwell_s', 'จอด (dwell)', 's', 2, lambda lo, hi: hi - lo > 1e-9))
    specs.append(('timeout_s', 'timeout', 's', 0, lambda lo, hi: hi - lo > 1e-9))
    for col, lab, unit, dec, differs in specs:
        vals = sx.clean(g[col]) if col in g.columns else np.zeros(0)
        if len(vals) and differs(float(vals.min()), float(vals.max())):
            out.append('%s ปน (OFF %s · ON %s %s)' % (lab, _rng(sx.clean(o[col]), dec), _rng(sx.clean(c[col]), dec), unit))
    if kind != 'still' and 'a0_grp' in g.columns:
        ag = set(x for x in g['a0_grp'].map(_kv) if x is not None)
        if len(ag) > 1:
            out.append('มุมเริ่มปน (%s) ดูตารางสถิติข้างล่างที่แยกตามมุมแล้ว' % ', '.join(sorted(ag, key=lambda x: _sortkey((x,)))))
    if kind != 'damp' and 'sync' in g.columns:
        sv = [x for x in g['sync'].map(_kv) if x is not None]
        if len(set(sv)) > 1:
            def cnt(d):
                xs = [x for x in d['sync'].map(_kv) if x is not None]
                return '%d/%d' % (sum(xs), len(xs))
            out.append('เข้าจังหวะปน (OFF %s · ON %s รอบที่เข้าจังหวะ)' % (cnt(o), cnt(c)))
    return out


def web_summary(df, kind, fw_split=False, by_thr=False):
    """ตารางสรุปแบบเดียวกับ renderSummary / renderSummarySwung / renderSummaryDamp ในหน้าเว็บ (index.html)
    df = แถวที่ valid แล้ว (end ok/timeout) → list ของ dict (ตัวเลข + ข้อความที่แสดงแบบเว็บ)"""
    d = _rows_for(df, kind).copy()
    d['fw'] = d['firmware_b1'].map(lambda x: gd.family(x) or '(ไม่ระบุ)') if len(d) else []
    keys, uniq = group_keys(d, kind, fw_split, by_thr)
    out = []
    for key in uniq:
        g = d[_match(d, keys, key)]
        kv = dict(zip(keys, key))
        o, c = g[g['mode'] == 0], g[g['mode'] == 1]
        oE, cE = _est(o), _est(c)
        thr = sorted(set(float(x) for x in g['thr_deg'].dropna()))
        rec = dict(key=key, keys=keys, cond=cond_label(key, keys), n_off=len(o), n_on=len(c), est_off=oE, est_on=cE,
                   thr_values=thr, thr_mixed=len(thr) > 1)
        for k, v in zip(keys, key):
            rec[k] = v
        hv = sorted(set(float(x) for x in g['hold_s'].dropna()))
        rec['hold_mixed'] = len(hv) > 1
        if kind == 'still':
            om, cm = _mean(o, 'max_swing_moving_deg'), _mean(c, 'max_swing_moving_deg')
            oa, ca = _mean(o, 'max_swing_after_deg'), _mean(c, 'max_swing_after_deg')
            os_, cs = _mean(_sel(o, 'set'), 'settle_s'), _mean(_sel(c, 'set'), 'settle_s')
            ot, ct = _mean(_sel(o, 'set'), 'total_s'), _mean(_sel(c, 'set'), 'total_s')
            with np.errstate(divide='ignore', invalid='ignore'):
                dpct = (om - cm) / om * 100 if fin(om) and om != 0 else NAN
                ratio = ot / ct if fin(ot) and fin(ct) and ct != 0 else NAN
            est = '~' if (oE or cE) else ''
            rec.update(mm_off=om, mm_on=cm, reduction_pct=dpct, ma_off=oa, ma_on=ca, settle_off=os_, settle_on=cs,
                       total_off=ot, total_on=ct, faster_x=ratio)
            rec['disp'] = ['%s g' % js_num(kv['mass_g']), '%s cm' % js_num(kv['rope_mm'] / 10.0), '×%s' % js_num(kv['trips']),
                           '%d/%d' % (len(o), len(c)), fnum(om, 2) + '°', fnum(cm, 2) + '°',
                           (js_fixed(dpct, 0) + '%') if fin(dpct) else '–', fnum(oa, 2) + '°', fnum(ca, 2) + '°',
                           ('~' if oE and fin(os_) else '') + js_fixed(os_, 1), ('~' if cE and fin(cs) else '') + js_fixed(cs, 2),
                           ('~' if oE and fin(ot) else '') + js_fixed(ot, 1), ('~' if cE and fin(ct) else '') + js_fixed(ct, 1),
                           (est + js_fixed(ratio, 1) + ' เท่า') if fin(ratio) else '–']
        elif kind == 'swung':
            o0, c0 = _mean(o, 'start_amp_deg'), _mean(c, 'start_amp_deg')
            os_, cs = _mean(_sel(o, 'sa'), 'still_at_s'), _mean(_sel(c, 'sa'), 'still_at_s')
            oa, ca = _mean(o, 'max_swing_after_deg'), _mean(c, 'max_swing_after_deg')
            ot, ct = _mean(_sel(o, 'set'), 'total_s'), _mean(_sel(c, 'set'), 'total_s')
            ratio = os_ / max(cs, 0.1) if fin(os_) and fin(cs) else NAN
            rec.update(a0_off=o0, a0_on=c0, still_at_off=os_, still_at_on=cs, faster_x=ratio, ma_off=oa, ma_on=ca,
                       total_off=ot, total_on=ct)
            rec['disp'] = ['%s g' % js_num(kv['mass_g']), '%s cm' % js_num(kv['rope_mm'] / 10.0), '×%s' % js_num(kv['trips']),
                           '%d/%d' % (len(o), len(c)), fnum(o0, 1) + '°', fnum(c0, 1) + '°',
                           ('~' if oE and fin(os_) else '') + js_fixed(os_, 1), ('~' if cE and fin(cs) else '') + js_fixed(cs, 2),
                           (('~' if (oE or cE) else '') + js_fixed(ratio, 1 if ratio < 10 else 0) + ' เท่า') if fin(ratio) else '–',
                           fnum(oa, 2) + '°', fnum(ca, 2) + '°',
                           ('~' if oE and fin(ot) else '') + js_fixed(ot, 1), ('~' if cE and fin(ct) else '') + js_fixed(ct, 1)]
        else:
            oa, ca = _mean(o, 'max_swing_moving_deg'), _mean(c, 'max_swing_moving_deg')
            os_, cs = _mean(_sel(o, 'set'), 'settle_s'), _mean(_sel(c, 'set'), 'settle_s')
            ratio = os_ / cs if fin(os_) and fin(cs) and cs != 0 else NAN
            cov = _mean(c, 'overshoot_mm')
            rec.update(start_off=oa, start_on=ca, settle_off=os_, settle_on=cs, faster_x=ratio, overshoot_on=cov)
            rec['disp'] = ['%s g' % js_num(kv['mass_g']), '%s cm' % js_num(kv['rope_mm'] / 10.0), '%d/%d' % (len(o), len(c)),
                           fnum(oa, 1) + '°', fnum(ca, 1) + '°',
                           ('~' if oE and fin(os_) else '') + js_fixed(os_, 1), ('~' if cE and fin(cs) else '') + js_fixed(cs, 2),
                           (('~' if (oE or cE) else '') + js_fixed(ratio, 1 if ratio < 10 else 0) + ' เท่า') if fin(ratio) else '–',
                           js_fixed(cov, 1)]
        if fw_split:
            rec['disp'] = [str(kv['fw'])] + rec['disp']
        if by_thr:
            rec['disp'] = rec['disp'] + [js_num(kv['thr_deg'])]
        notes = []
        if rec['thr_mixed']:
            notes.append('thr ปน (%s°)' % ', '.join(js_num(x) for x in thr))
        if rec['hold_mixed']:
            notes.append('hold ปน (%s s)' % ', '.join(js_num(x) for x in hv))
        mx = mix_notes(o, c, kind)
        rec['mix'] = mx
        notes += mx
        rec['note'] = ' · '.join(notes)
        out.append(rec)
    return out


WEB_HEAD = {
    'still': ['มวล', 'เชือก', 'รอบ', 'n ปิด/เปิด', 'แกว่งตอนวิ่ง ปิด', 'เปิด', 'ลดลง', 'ค้างหลังจอด ปิด', 'เปิด',
              'รอนิ่ง ปิด s', 'เปิด s', 'เวลารวม ปิด s', 'เปิด s', 'เร็วขึ้น'],
    'swung': ['มวล', 'เชือก', 'รอบ', 'n ปิด/เปิด', 'แกว่งตอนออกตัว ปิด', 'เปิด', 'หยุดแกว่งที่ ปิด s', 'เปิด s', 'เร็วขึ้น',
              'ค้างหลังจอด ปิด', 'เปิด', 'เวลารวม ปิด s', 'เปิด s'],
    'damp': ['มวล', 'เชือก', 'n ปิด/เปิด', 'มุมเริ่ม ปิด', 'มุมเริ่ม เปิด', 'เวลานิ่ง ปิด s', 'เวลานิ่ง เปิด s', 'เร็วขึ้น',
             'รถออกไปไกลสุด (เปิด) mm'],
}


def web_table_md(summ, kind, fw_split=False, by_thr=False):
    head = (['เฟิร์มแวร์'] if fw_split else []) + WEB_HEAD[kind] + (['thr (°)'] if by_thr else []) + ['หมายเหตุ']
    return md_table(head, [s['disp'] + [s['note'] or ''] for s in summ])


def summary_csv_rows(summ, kind):
    rows = []
    for s in summ:
        r = {k: s[k] for k in s['keys'] if k != 'thr_deg'}
        r.update(n_off=s['n_off'], n_on=s['n_on'])
        for k in ('mm_off', 'mm_on', 'reduction_pct', 'ma_off', 'ma_on', 'settle_off', 'settle_on', 'total_off', 'total_on',
                  'a0_off', 'a0_on', 'still_at_off', 'still_at_on', 'start_off', 'start_on', 'overshoot_on', 'faster_x'):
            if k in s:
                r[k] = s[k]
        r.update(estimated_off='~' if s['est_off'] else '', estimated_on='~' if s['est_on'] else '',
                 thr_values=';'.join(js_num(x) for x in s['thr_values']), note=s['note'])
        rows.append(r)
    return rows


SUMMARY_COLS = {
    'still': ['mass_g', 'rope_mm', 'trips', 'n_off', 'n_on', 'mm_off', 'mm_on', 'reduction_pct', 'ma_off', 'ma_on',
              'settle_off', 'settle_on', 'total_off', 'total_on', 'faster_x', 'estimated_off', 'estimated_on', 'thr_values', 'note'],
    'swung': ['mass_g', 'rope_mm', 'trips', 'n_off', 'n_on', 'a0_off', 'a0_on', 'still_at_off', 'still_at_on', 'faster_x',
              'ma_off', 'ma_on', 'total_off', 'total_on', 'estimated_off', 'estimated_on', 'thr_values', 'note'],
    'damp': ['mass_g', 'rope_mm', 'n_off', 'n_on', 'start_off', 'start_on', 'settle_off', 'settle_on', 'faster_x',
             'overshoot_on', 'estimated_off', 'estimated_on', 'thr_values', 'note'],
}


# ================================================================== statistics per condition
EST_WHY = 'มีค่าประมาณ (~)'


def stats_rows(df, kind, fw_split=False, scope='main'):
    """สถิติต่อเงื่อนไข · จัดกลุ่มละเอียดกว่าตารางแบบเว็บ: แยก thr / hold / เข้าจังหวะ ถ้าข้อมูลมีหลายค่า (group_keys split_settings)
    กลุ่มที่มีรอบหมดเวลาก่อนนิ่ง (~: เวลาเป็นค่าคาดการณ์ 2 จุด หรือไม่มีค่า) ของค่าเวลา → ไม่ทำ t-test/CI (ค่าถูกตัดตอน ไม่ใช่ค่าวัด)"""
    d = _rows_for(df, kind).copy()
    d['fw'] = d['firmware_b1'].map(lambda x: gd.family(x) or '(ไม่ระบุ)') if len(d) else []
    keys, uniq = group_keys(d, kind, fw_split, split_settings=True)
    out = []
    for key in uniq:
        g = d[_match(d, keys, key)]
        o, c = g[g['mode'] == 0], g[g['mode'] == 1]
        mix = ' · '.join(mix_notes(o, c, kind))
        for col, label, unit, mode, role in KINDS[kind]['metrics']:
            so, sc = _sel(o, mode), _sel(c, mode)
            est_o = _est(o) if mode in ('set', 'sa') else False
            est_c = _est(c) if mode in ('set', 'sa') else False
            floor = 0.1 if (kind == 'swung' and col == 'still_at_s') else None
            cmpd = sx.compare(so[col], sc[col], want_ratio=col in RATIO_METRICS, ratio_floor=floor)
            if role != 'main':                       # balance = เช็กว่าเริ่มพอ ๆ กัน (ไม่ใช่ "ลดลง") · desc = ดูค่าอย่างเดียว
                cmpd.update(pct_red=NAN, pct_red_lo=NAN, pct_red_hi=NAN, ratio=NAN, ratio_lo=NAN, ratio_hi=NAN, ci_why='')
            if role == 'desc':
                cmpd.update(t=NAN, df=NAN, p=NAN, g=NAN, welch_why='แสดงค่าอย่างเดียว')
            if (est_o or est_c) and role == 'main':  # ค่าที่ถูกตัดตอน/คาดการณ์ → ไม่มี p-value/CI (ข้อผิดพลาดไม่เป็นแบบที่ t-test สมมติ)
                cmpd.update(t=NAN, df=NAN, p=NAN, g=NAN, pct_red_lo=NAN, pct_red_hi=NAN, ratio_lo=NAN, ratio_hi=NAN,
                            welch_why=EST_WHY, ci_why=EST_WHY)
            r = dict(scope=scope, test=kind, cond=cond_label(key, keys), metric=col, metric_th=label, unit=unit, role=role,
                     estimated_off='~' if est_o else '', estimated_on='~' if est_c else '', mix_note=mix, key=key, keys=keys)
            for k, v in zip(keys, key):
                r[k] = v
            r.update(cmpd)
            out.append(r)
    return out


STATS_COLS = ['scope', 'test', 'cond', 'fw', 'mass_g', 'rope_mm', 'trips', 'a0_grp', 'thr_deg', 'hold_s', 'sync', 'metric', 'metric_th', 'unit',
              'role', 'n_off', 'mean_off', 'sd_off', 'ci_lo_off', 'ci_hi_off', 'n_on', 'mean_on', 'sd_on', 'ci_lo_on', 'ci_hi_on',
              'diff', 'pct_red', 'pct_red_lo', 'pct_red_hi', 'ratio', 'ratio_lo', 'ratio_hi', 't', 'df', 'p', 'g',
              'estimated_off', 'estimated_on', 'welch_why', 'ci_why', 'mix_note']


def stats_table_md(rows):
    head = ['เงื่อนไข', 'ค่าที่เทียบ', 'OFF mean ± SD (n)', 'ON mean ± SD (n)', 'ลดลง % [95% CI]', 'OFF/ON [95% CI]',
            'Welch t (df)', 'p', 'Hedges g']
    out = []
    for r in rows:
        u = r['unit']

        def ms(mean, sd, n, est):
            if not n:
                return '– (0)'
            d = dec_for(u, mean)
            s = ('~' if est else '') + js_fixed(mean, d)
            s += (' ± ' + js_fixed(sd, d)) if fin(sd) else ''
            return s + ' %s (%d)' % (u, n)
        red = '–' if r.get('role') == 'main' else ('(เช็กสมดุล)' if r.get('role') == 'balance' else '(ดูค่า)')
        est = '~' if (r['estimated_off'] or r['estimated_on']) else ''
        if fin(r['pct_red']):
            red = est + js_fixed(r['pct_red'], 0) + '%'
            red += (' [%s, %s]' % (js_fixed(r['pct_red_lo'], 0), js_fixed(r['pct_red_hi'], 0))) if fin(r['pct_red_lo']) else ' [–]'
        rat = '–'
        if fin(r.get('ratio')):
            rat = est + js_fixed(r['ratio'], 1 if r['ratio'] < 10 else 0) + '×'
            rat += (' [%s, %s]' % (js_fixed(r['ratio_lo'], 1), js_fixed(r['ratio_hi'], 1))) if fin(r['ratio_lo']) else ' [–]'
        tt = ('%s (%s)' % (js_fixed(r['t'], 2), js_fixed(r['df'], 1))) if fin(r['t']) else '– (%s)' % (r['welch_why'] or 'n<2')
        if r.get('role') == 'desc':
            tt = '–'
        out.append([r['cond'], r['metric_th'], ms(r['mean_off'], r['sd_off'], r['n_off'], r['estimated_off']),
                    ms(r['mean_on'], r['sd_on'], r['n_on'], r['estimated_on']), red, rat, tt, fmt_p(r['p']), js_fixed(r['g'], 2)])
    return md_table(head, out)


# ================================================================== figures
def setup_fonts():
    global FONT_OK
    fams = []
    for f in sorted((HERE / 'fonts').glob('*.ttf')):
        try:
            font_manager.fontManager.addfont(str(f))
            fams.append(font_manager.FontProperties(fname=str(f)).get_name())
        except (OSError, RuntimeError):
            continue
    FONT_OK = 'IBM Plex Sans Thai' in fams
    plt.rcParams.update({
        'font.family': ['IBM Plex Sans Thai', 'DejaVu Sans'] if FONT_OK else ['DejaVu Sans'],
        'font.size': 14, 'axes.titlesize': 16, 'axes.labelsize': 14, 'legend.fontsize': 12,
        'xtick.labelsize': 12, 'ytick.labelsize': 12, 'figure.facecolor': 'white', 'axes.facecolor': 'white',
        'savefig.facecolor': 'white', 'axes.edgecolor': INK2, 'axes.labelcolor': INK, 'text.color': INK,
        'xtick.color': INK2, 'ytick.color': INK2, 'axes.spines.top': False, 'axes.spines.right': False,
        'axes.grid': True, 'grid.color': GRID, 'grid.linewidth': 1.0, 'axes.axisbelow': True,
        'axes.unicode_minus': False, 'lines.linewidth': 2.0, 'svg.hashsalt': 'gantry',
    })


def save(fig, path):
    fig.savefig(path, dpi=100, metadata={'Software': None})
    plt.close(fig)


def _jit(n, w=0.10):
    return np.linspace(-w, w, n) if n > 1 else np.zeros(n)


def group_keys_of(d, keys):
    return sorted(set(tuple(_kv(v) for v in row) for row in d[keys].itertuples(index=False, name=None)), key=_sortkey) if len(d) else []


def dot_panel(ax, d, keys, conds, col, mode, ylabel, title, logy=False):
    for gi, key in enumerate(conds):
        g = _sel(d[_match(d, keys, key)], mode)
        for md, color, dx in ((0, OFF_C, -0.2), (1, ON_C, 0.2)):
            s = g[g['mode'] == md].sort_values(['epoch', 'uid'], kind='mergesort')
            y = s[col].to_numpy(float)
            est = s['settle_type'].fillna(0).astype(int).to_numpy() == 2 if mode in ('set', 'sa') else np.zeros(len(s), bool)
            xs = gi + dx + _jit(len(y))
            if len(y):
                ax.scatter(xs[~est], y[~est], s=70, color=color, edgecolor='white', linewidth=1.2, zorder=3)
                ax.scatter(xs[est], y[est], s=70, facecolor='white', edgecolor=color, linewidth=2.0, zorder=3)
                dsc = sx.describe(y)
                if dsc['n'] >= 2 and fin(dsc['ci_lo']):
                    lo = max(dsc['ci_lo'], 1e-3) if logy else dsc['ci_lo']
                    ax.errorbar(gi + dx, dsc['mean'], yerr=[[dsc['mean'] - lo], [dsc['ci_hi'] - dsc['mean']]],
                                fmt='none', ecolor=INK, elinewidth=2, capsize=7, zorder=4)
                ax.plot([gi + dx - 0.14, gi + dx + 0.14], [dsc['mean']] * 2, color=INK, linewidth=3, zorder=4)
    ax.set_xticks(range(len(conds)))
    ax.set_xticklabels([cond_label(k, keys).replace(' · ', '\n') for k in conds])
    ax.set_xlim(-0.6, len(conds) - 0.4)
    ax.grid(False, axis='x')
    ax.set_ylabel(ylabel)
    ax.set_title(title, loc='left')
    if logy:
        log_axis(ax)
    else:
        ax.set_ylim(bottom=0)


def log_axis(ax):
    """แกน log ที่อ่านง่าย: ตัวเลขธรรมดา 0.5, 1, 2, 5, 10, 20, 50 … (ไม่ใช้ 10^x)"""
    from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter
    ax.set_yscale('log')
    ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: js_num(float('%.3g' % v))))
    ax.yaxis.set_minor_formatter(NullFormatter())


def legend_handles(est=False):
    h = [Line2D([], [], marker='o', linestyle='', markersize=10, color=OFF_C, label='OFF ปิดระบบกันแกว่ง'),
         Line2D([], [], marker='o', linestyle='', markersize=10, color=ON_C, label='ON เปิดระบบกันแกว่ง'),
         Line2D([], [], color=INK, linewidth=3, label='ค่าเฉลี่ย (เส้นตั้ง = 95% CI)')]
    if est:
        h.append(Line2D([], [], marker='o', linestyle='', markersize=10, markerfacecolor='white', markeredgecolor=INK2,
                        markeredgewidth=2, label='~ ค่าประมาณ (หมดเวลาก่อนนิ่ง)'))
    return h


def fig_kind(d, kind, path):
    keys = list(KINDS[kind]['keys'])
    if kind != 'still' and 'a0_grp' in d.columns and len(set(d['a0_grp'].map(_kv))) > 1:
        keys.append('a0_grp')                           # เริ่มคนละมุม → คนละช่องในรูป
    conds = group_keys_of(d, keys)
    if not conds:
        return False
    panels = KINDS[kind]['metrics'][:3] if kind != 'still' else [KINDS[kind]['metrics'][i] for i in (0, 1, 3)]
    unit_name = {'°': 'องศา (°)', 's': 'วินาที (s)', 'mm': 'มิลลิเมตร (mm)'}
    fig, axs = plt.subplots(1, len(panels), figsize=(16, 9))
    any_est = False
    for ax, (col, label, unit, mode, role) in zip(np.atleast_1d(axs), panels):
        vals = sx.clean(_sel(d, mode)[col])
        logy = unit == 's' and len(vals) and vals.min() > 0 and vals.max() / max(vals.min(), 1e-9) > 30
        dot_panel(ax, d, keys, conds, col, mode, unit_name.get(unit, unit) + (' · สเกล log' if logy else ''), label, logy=bool(logy))
        if mode in ('set', 'sa') and (d['settle_type'].fillna(0).astype(int) == 2).any():
            any_est = True
    fig.suptitle('%s — OFF vs ON แยกตามเงื่อนไข (มวล · เชือก%s)' % (KINDS[kind]['title'], ' · จำนวนรอบ' if kind != 'damp' else ''),
                 x=0.01, ha='left', fontsize=18)
    fig.legend(handles=legend_handles(any_est), loc='lower center', ncol=4, frameon=False)
    fig.tight_layout(rect=(0, 0.06, 1, 0.96))
    save(fig, path)
    return True


def pick_pair(d, base, good=None):
    """รอบ OFF + ON ที่มีกราฟ จากเงื่อนไขที่มีข้อมูลมากที่สุด (เลือกรอบล่าสุดของแต่ละฝั่ง) → (cond, off_row, on_row)
    good = ชุด uid ที่อ่านกราฟได้จริง (≥ 3 จุด, ช่วงเดียว) จากตาราง trace_quality — กันรูปตัวอย่างพังเพราะไฟล์เสีย"""
    t = d[d['has_trace']]
    if good is not None:
        t = t[t['uid'].isin(good)]
    if not len(t):
        return None
    best = None
    for key, g in t.groupby(['mass_g', 'rope_mm', 'trips'], sort=True):
        o, c = g[g['mode'] == 0], g[g['mode'] == 1]
        if len(o) and len(c):
            score = (len(g), key)
            if best is None or score > best[0]:
                best = (score, key, o.sort_values(['epoch', 'uid']).iloc[-1], c.sort_values(['epoch', 'uid']).iloc[-1])
    if best is None:
        return None
    return best[1], best[2], best[3]


def _try_trace(base, r):
    try:
        tr = gd.load_trace(base / r['trace_path'])
    except Exception:                                   # noqa: BLE001 — ไฟล์เสียไม่ควรทำให้ทั้งรายงานล้ม (ตาราง trace_quality บอกไว้แล้ว)
        return None
    return tr if len(tr) >= 3 else None


def fig_trace_pair(d, base, kind, path, good=None):
    pr = pick_pair(d, base, good)
    if pr is None:
        return None
    key, ro, rc = pr
    trs = [_try_trace(base, ro), _try_trace(base, rc)]
    if any(t is None for t in trs):
        return None
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(16, 9), sharex=True, gridspec_kw=dict(height_ratios=[3, 2]))
    for r, color, lab, tr in ((ro, OFF_C, 'OFF ปิดระบบ', trs[0]), (rc, ON_C, 'ON เปิดระบบ', trs[1])):
        a1.plot(tr['t_s'], tr['theta_deg'], color=color, linewidth=1.8, label='%s · %s' % (lab, r['time_local'][:16].replace('T', ' ')))
        a2.plot(tr['t_s'], tr['x_mm'], color=color, linewidth=2.0)
        if kind != 'damp' and fin(r['profile_s']):
            for ax in (a1, a2):
                ax.axvline(float(r['profile_s']), color=color, linestyle='--', linewidth=1.2)
    a1.axhline(0, color=INK2, linewidth=1)
    a1.set_ylabel('มุมเชือก θ (°)')
    a2.set_ylabel('ตำแหน่งรถ x (mm)')
    a2.set_xlabel('เวลานับจากสั่งหยุดแกว่ง (s)' if kind == 'damp' else 'เวลานับจากออกตัว (s)  · เส้นประ = จอดครั้งสุดท้าย')
    a1.legend(loc='upper right', frameon=False)
    keys = ('mass_g', 'rope_mm') if kind == 'damp' else ('mass_g', 'rope_mm', 'trips')
    kk = key[:2] if kind == 'damp' else key
    a1.set_title('ตัวอย่างกราฟรายรอบ (telemetry ของบอร์ด): %s · %s' % (KINDS[kind]['title'], cond_label(kk, keys)), loc='left')
    fig.tight_layout()
    save(fig, path)
    return ro['uid'], rc['uid']


def fig_crosscheck(chk, path):
    fields = ['max_swing_moving_deg', 'max_swing_after_deg', 'settle_s', 'still_at_s', 'overshoot_mm', 'profile_s']
    c = chk[chk['field'].isin(fields) & chk['board'].notna() & chk['trace'].notna()]
    c = c[np.isfinite(c['hi'].astype(float)) & ~c['partial_start'].astype(bool)]   # เฉพาะช่องที่เช็กสองทาง ไม่รวมกราฟที่เริ่มกลางรอบ
    if not len(c):
        return False
    fig, axs = plt.subplots(2, 3, figsize=(16, 9))
    for ax, f in zip(axs.ravel(), fields):
        s = c[c['field'] == f]
        ax.set_title('%s (%s)' % (mt.FIELD_TH.get(f, f), {'max_swing_moving_deg': '°', 'max_swing_after_deg': '°', 'settle_s': 's',
                                                       'still_at_s': 's', 'overshoot_mm': 'mm', 'profile_s': 's'}[f]), loc='left')
        if not len(s):
            ax.text(0.5, 0.5, 'ไม่มีข้อมูล', ha='center', va='center', transform=ax.transAxes, color=INK2)
            continue
        good = s['ok'].astype(object) == True  # noqa: E712
        lo = float(min(s['board'].min(), s['trace'].min()))
        hi = float(max(s['board'].max(), s['trace'].max()))
        pad = (hi - lo) * 0.05 + 1e-3
        ax.plot([lo - pad, hi + pad], [lo - pad, hi + pad], color=INK2, linewidth=1, linestyle='--', zorder=1)
        ax.scatter(s['trace'][good], s['board'][good], s=55, color=OFF_C, edgecolor='white', zorder=3, label='อยู่ในช่วงที่ควรเป็น')
        if (~good).any():
            ax.scatter(s['trace'][~good], s['board'][~good], s=70, marker='X', color='#ec4647', zorder=4, label='นอกช่วง')
        ax.set_xlabel('คำนวณใหม่จากกราฟรายรอบ (telemetry)')
        ax.set_ylabel('ค่าที่บอร์ดสรุปไว้')
    fig.suptitle('ตัวเลขสรุปของบอร์ด vs คำนวณใหม่จากกราฟรายรอบของบอร์ดเอง (จุดควรอยู่บนเส้นประ y = x · กากบาทแดง = นอกช่วง)',
                 x=0.01, ha='left', fontsize=17)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    save(fig, path)
    return True


def fig_physics(ph, d, base, path):
    p = ph[ph['L_eff_mm'].notna() & (ph['mode'] == 0)]
    ex = ph[ph['lam_per_s'].notna() & (ph['n_periods'] >= 4) & (ph['mode'] == 0)]

    if not len(p) and not len(ex):
        return False
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(16, 9))
    mark = {100: 'o', 200: 's', 500: '^'}
    if len(p):
        for m in sorted(set(p['mass_g'].dropna())):
            s = p[p['mass_g'] == m]
            a1.scatter(s['rope_mm'] + _jit(len(s), 2.0), s['L_eff_mm'], s=90, marker=mark.get(int(m), 'D'), color=INK,
                       edgecolor='white', linewidth=1.0, zorder=3, label='ก้อน %s g' % js_num(m))
        rr = np.array([min(p['rope_mm'].min(), 140), max(p['rope_mm'].max(), 260)])
        a1.plot(rr, rr, color=INK2, linestyle='--', linewidth=1.2, label='L = ความยาวเชือก')
        a1.plot(rr, rr + mt.COM_GUESS_MM, color=OFF_C, linestyle=':', linewidth=2.0,
                label='L = เชือก + 5 mm (ค่าเริ่มต้นที่บอร์ดใช้ก่อนวัดชุดนั้นเอง)')
        a1.legend(frameon=False, loc='upper left')
    else:
        a1.text(0.5, 0.5, 'ไม่มีช่วงแกว่งอิสระพอวัดคาบ', ha='center', va='center', transform=a1.transAxes, color=INK2)
    a1.set_xlabel('ความยาวเชือกที่เลือกในเว็บ (mm)')
    a1.set_ylabel('ความยาวเทียบเท่าจากคาบที่วัดได้ L_eff (mm)')
    a1.set_title('ปิดระบบ: คาบที่วัดได้ → ความยาวเทียบเท่า L_eff = g(T0/2π)²', loc='left')
    if len(ex):
        exd = ex[ex['test'] == 'damp']
        pool = (exd if len(exd) else ex).sort_values(['n_periods', 'uid'], kind='mergesort')
        tr = None
        for i_ in range(len(pool) - 1, -1, -1):          # รอบที่มีคาบมากสุดที่อ่านไฟล์ได้
            r = pool.iloc[i_]
            tr = _try_trace(base, d[d['uid'] == r['uid']].iloc[0])
            if tr is not None:
                break
    if len(ex) and tr is not None:
        tt = tr['t_s'].to_numpy(float)
        A = tr['amp_deg'].to_numpy(float)
        th = tr['theta_deg'].to_numpy(float)
        sel = (tt >= r['free_from_s']) & (tt <= r['free_to_s'])
        t0 = float(r['free_from_s'])
        pk_t, pk_a = mt._quiet(mt.half_cycle_peaks, tt[sel], th[sel], A[sel])
        a2.plot(tt[sel] - t0, A[sel], color=OFF_C, linewidth=2.2, label='OFF: แอมพลิจูด (แกว่งอิสระ รถจอด)')
        if len(pk_t):
            a2.scatter(pk_t - t0, pk_a, s=28, color=OFF_C, edgecolor='white', linewidth=0.8, zorder=3, label='OFF: ยอด |θ| ทุกครึ่งคาบ')
        ff = mt._quiet(mt.decay_fit, tt[sel], A[sel])
        if fin(ff['lam']):
            xx = np.array([float(tt[sel][0]), float(tt[sel][-1])])
            a2.plot(xx - t0, np.exp(ff['lnA0'] - ff['lam'] * xx), color=INK, linestyle='--', linewidth=1.5,
                    label='ฟิต exp ฝั่ง OFF: τ = %s s, ζ = %s' % (js_fixed(r['tau_s'], 1), js_fixed(r['zeta'], 4)))
        on = ph[(ph['mode'] == 1) & ph['closed_lam_per_s'].notna() & (ph['mass_g'] == r['mass_g']) &
                (ph['rope_mm'] == r['rope_mm']) & (ph['test'] == r['test'])]
        tro = None
        on = on.sort_values(['uid'], kind='mergesort')
        for i_ in range(len(on) - 1, -1, -1):
            ro = on.iloc[i_]
            rowo = d[d['uid'] == ro['uid']].iloc[0]
            tro = _try_trace(base, rowo)
            if tro is not None:
                break
        if tro is not None:
            to = tro['t_s'].to_numpy(float)
            ts0 = float(rowo['profile_s']) if fin(rowo['profile_s']) else 0.0
            so = (tro['state'].to_numpy(float) == 5) & (to >= ts0)
            ao = tro['amp_deg'].to_numpy(float)[so]
            if fin(ro['closed_tau_s']):
                lab_on = 'ON: แอมพลิจูด (ลดแบบ exponential · τ เทียบเท่า %s s)' % js_fixed(ro['closed_tau_s'], 2)
            elif fin(ro['dAdt_measured_deg_s']):
                lab_on = 'ON: แอมพลิจูด (ลดแบบเส้นตรง ~%s °/s = รถชนเพดานความเร็ว)' % js_fixed(ro['dAdt_measured_deg_s'], 1)
            else:
                lab_on = 'ON: แอมพลิจูด'
            a2.plot(to[so] - ts0, np.maximum(ao, 1e-3), color=ON_C, linewidth=2.2, label=lab_on)
        log_axis(a2)
        a2.set_title('การหายแกว่ง %s · %s g · %s cm' % ('หยุดอยู่กับที่' if r['test'] == 'damp' else 'หลังจอด',
                                                    js_num(r['mass_g']), js_num(r['rope_mm'] / 10.0)), loc='left')
        a2.legend(frameon=True, facecolor='white', edgecolor=GRID, framealpha=0.95, loc='center right')
        a2.set_xlabel('เวลา (s) นับจากเริ่มช่วงที่ดู' if r['test'] != 'damp' else 'เวลานับจากสั่งหยุดแกว่ง (s)')
    else:
        a2.text(0.5, 0.5, 'ไม่มีช่วงแกว่งอิสระพอฟิตความหน่วง', ha='center', va='center', transform=a2.transAxes, color=INK2)
        a2.set_xlabel('เวลา (s)')
    a2.set_ylabel('แอมพลิจูด (°) · สเกล log')
    fig.tight_layout()
    save(fig, path)
    return True


def fig_legacy(L, path):
    v = L[L['valid']]
    if not len(v):
        return False
    eras = [e for e in sorted(set(v['era']), key=gd.era_order)]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(16, 9))
    for ax, tg, col, sel, ttl in ((a1, 'damp', 'settle_s', 'set', 'แกว่งก่อนแล้วสั่งหยุด: เวลาจนนิ่ง (s)'),
                                  (a2, 'shuttle_swung', 'still_at_s', 'sa', 'ไป-กลับ ออกตัวตอนแกว่ง: หยุดแกว่งที่ (s)')):
        g = _sel(v[v['test_group'] == tg], sel)
        for i, e in enumerate(eras):
            for md, color, dx in ((0, OFF_C, -0.18), (1, ON_C, 0.18)):
                gg = g[(g['era'] == e) & (g['mode'] == md)].sort_values(['epoch', 'uid'], kind='mergesort')
                y = gg[col].to_numpy(float)
                es = gg['settle_type'].fillna(0).astype(int).to_numpy() == 2
                k_ = np.isfinite(y) & (y > 0)
                y, es = y[k_], es[k_]
                if len(y):
                    xs = i + dx + _jit(len(y), 0.08)
                    ax.scatter(xs[~es], y[~es], s=55, color=color, edgecolor='white', zorder=3)
                    ax.scatter(xs[es], y[es], s=55, facecolor='white', edgecolor=color, linewidth=2, zorder=3)
        ax.set_xticks(range(len(eras)))
        ax.set_xticklabels([e.replace('_or_', '/').replace('v9/t10', 'v9/T10') for e in eras])
        ax.grid(False, axis='x')
        log_axis(ax)
        ax.set_title(ttl, loc='left')
        ax.set_xlabel('ยุคเฟิร์มแวร์ (เก่า → ใหม่)')
    a1.set_ylabel('วินาที (สเกล log) · ค่า 0 ไม่แสดง')
    fig.suptitle('ข้อมูลเก่า (legacy) — ประวัติการพัฒนา ห้ามเทียบข้ามยุค (มุม/เกณฑ์/เงื่อนไขต่างกัน)', x=0.01, ha='left', fontsize=18)
    hh = legend_handles(True)
    fig.legend(handles=[hh[0], hh[1], hh[3]], loc='lower center', ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    save(fig, path)
    return True


# ================================================================== trace checks + physics for all runs with traces
def run_trace_checks(runs, base):
    chk, qual, phys = [], [], []
    for _, r in runs[runs['has_trace']].iterrows():
        common = dict(uid=r['uid'], time_local=r['time_local'], test_group=r['test_group'], anti_sway=r['anti_sway'],
                      mass_g=r['mass_g'], rope_mm=r['rope_mm'], in_main=bool(r['in_main']), source_kind=r['source_kind'])
        try:
            tr = gd.load_trace(base / r['trace_path'])
        except Exception as e:                           # noqa: BLE001 — ไฟล์เสีย 1 ไฟล์ต้องไม่ทำให้ทั้งรายงานล้ม
            qual.append(dict(common, error='อ่านกราฟไม่ได้: %s' % type(e).__name__))
            continue
        try:
            checks, info = mt.check_run(tr, r)
        except Exception as e:                           # noqa: BLE001
            qual.append(dict(common, n_samples=len(tr), error='คำนวณจากกราฟไม่ได้: %s: %s' % (type(e).__name__, str(e)[:80])))
            continue
        for c in checks:
            chk.append(dict(common, partial_start=bool(info.get('partial_start', False)),
                            late_start=bool(info.get('late_start', False)), **c))
        smp, kin = info.get('sampling') or {}, info.get('kin') or {}
        q = dict(common, n_samples=smp.get('n'), t_first_s=smp.get('t_first'), t_last_s=smp.get('t_last'),
                 dt_median_s=smp.get('dt_median'), n_gaps=smp.get('n_gaps'), max_gap_s=smp.get('max_gap_s'),
                 lost_samples=smp.get('lost_samples'), coverage_pct=100.0 * smp['coverage'] if fin(smp.get('coverage')) else NAN,
                 state_order_ok=smp.get('state_order_ok'), legs_seen=smp.get('max_leg'),
                 rows_json=r['trace_rows_json'], duration_json=r['trace_duration_json'],
                 x_vs_intv_rms_mm=kin.get('x_vs_intv_rms_mm'), x_vs_intv_max_mm=kin.get('x_vs_intv_max_mm'),
                 v_vs_a_median_abs=kin.get('v_vs_a_median_abs'), th_vs_om_rel_rms=kin.get('th_vs_om_rel_rms'),
                 n_checked=sum(1 for c in checks if c['ok'] is not None), n_ok=sum(1 for c in checks if c['ok'] is True),
                 n_bad=sum(1 for c in checks if c['ok'] is False), partial_start=bool(info.get('partial_start', False)),
                 late_start=bool(info.get('late_start', False)),
                 segments=int(info.get('segments', 1)), hold_inferred=str(info.get('hold_inferred') or ''),
                 error=info.get('why', '') if not checks else '')
        q['file_matches_json'] = bool(not fin(q['rows_json']) or q['rows_json'] == len(tr))
        qual.append(q)
        try:
            P = mt.physics_row(tr, r)
        except Exception as e:                           # noqa: BLE001
            P = {k: NAN for k in mt.PHYS_KEYS}
            P['kind'] = 'คำนวณไม่ได้: %s' % type(e).__name__
        phys.append(dict(common, mode=r['mode'], test=r['test'], end_reason_name=r['end_reason_name'], **P))
    chk = pd.DataFrame(chk, columns=CHK_COLS) if chk else pd.DataFrame(columns=CHK_COLS)
    qual = pd.DataFrame(qual) if qual else pd.DataFrame(columns=['uid', 'n_samples', 'segments', 'partial_start'])
    phys = pd.DataFrame(phys) if phys else pd.DataFrame(columns=PHYS_COLS)
    return chk, qual, phys


INV_COLS = ['uid', 'era', 'source_kind', 'test_group', 'anti_sway', 'end_reason_name', 'check', 'ok', 'detail']
CHK_COLS = ['uid', 'time_local', 'test_group', 'anti_sway', 'mass_g', 'rope_mm', 'in_main', 'source_kind', 'partial_start',
            'late_start', 'field', 'field_th', 'board', 'trace', 'lo', 'hi', 'diff', 'ok', 'one_sided', 'note']
PHYS_COLS = ['uid', 'time_local', 'test_group', 'anti_sway', 'mass_g', 'in_main', 'mode', 'test', 'end_reason_name'] + \
    [k for k in mt.PHYS_KEYS if k != 'rope_mm'] + ['rope_mm']


# ================================================================== output helpers
EXACT_COLS = {'p'}   # ไม่ปัด 6 ตำแหน่ง (p เล็ก ๆ จะกลายเป็น 0) → เขียนแบบเลขนัยสำคัญ 3 ตัว เช่น 5.94e-08


def write_csv(df, path, cols=None):
    if cols is not None:
        for c in cols:
            if c not in df.columns:
                df[c] = None
        df = df[[c for c in dict.fromkeys(cols)]]
    df = df.copy()
    for c in df.columns:
        if c in EXACT_COLS:
            df[c] = [('%.3g' % float(v)) if fin(v) else '' for v in df[c]]
            continue
        if df[c].dtype.kind == 'f':
            v = df[c].round(6)
            nn = v.dropna()
            if len(nn) and bool((nn == nn.round(0)).all()) and bool((nn.abs() < 2 ** 53).all()):
                v = v.astype('Int64')                 # ตัวเลขที่เป็นจำนวนเต็มทั้งคอลัมน์ → เขียน 500 แทน 500.0 (อ่านใน Excel ง่าย)
            df[c] = v
    df.to_csv(path, index=False, encoding='utf-8-sig', lineterminator='\r\n')


def fingerprint_lines(lines):
    h = hashlib.sha256()
    for ln in lines:
        h.update(ln.encode('utf-8'))
        h.update(b'\n')
    return h.hexdigest()


def code_fingerprint():
    """sha256 ของโค้ดวิเคราะห์ทุกไฟล์ (analysis/*.py) + requirements.txt (เวอร์ชันไลบรารีที่ล็อกไว้)"""
    h = hashlib.sha256()
    for p in sorted(list(HERE.glob('*.py')) + [HERE / 'requirements.txt'], key=lambda q: q.name):
        if p.exists():
            h.update(p.name.encode('utf-8'))
            h.update(p.read_bytes().replace(b'\r\n', b'\n'))
    return h.hexdigest()


def versions_line():
    import matplotlib as _mpl
    return 'Python %s · numpy %s · pandas %s · matplotlib %s' % (platform.python_version(), np.__version__, pd.__version__,
                                                                 _mpl.__version__)


def data_label(data_dir):
    try:
        return data_dir.resolve().relative_to(REPO.resolve()).as_posix() + '/'
    except ValueError:
        return '(โฟลเดอร์ภายนอก repo: …/%s/%s/)' % (data_dir.parent.name, data_dir.name)


# ================================================================== report
OUT_GLOBS = ('REPORT.md', 'tables/*.csv', 'figures/*.png')


class OutputLocked(Exception):
    """ไฟล์ผลลัพธ์เดิมบางไฟล์เขียนทับ/ลบไม่ได้ (เช่น เปิดค้างใน Excel) → ไม่แตะอะไรเลย"""


def _outputs(out_dir):
    return sorted(p for g in OUT_GLOBS for p in Path(out_dir).glob(g) if p.is_file())


def preflight(out_dir):
    """เช็กก่อนว่าไฟล์ผลลัพธ์เดิมทุกไฟล์เขียนทับ/ลบได้ (Windows: ไฟล์ที่ Excel เปิดค้างไว้จะเขียนไม่ได้)"""
    locked = []
    for p in _outputs(out_dir):
        try:
            with open(p, 'r+b'):
                pass
        except OSError:
            locked.append(p)
    if locked:
        raise OutputLocked('\n'.join('  - %s' % q for q in locked))


def swap_in(tmp, out_dir):
    """ย้ายผลลัพธ์ที่สร้างเสร็จแล้ว (tmp) เข้า out_dir: เขียนทับไฟล์เดิม + ลบไฟล์เก่าที่ไม่มีแล้ว (รูปของตารางที่หายไป ฯลฯ)
    เช็กก่อนแตะไฟล์จริง: ไฟล์เดิมทุกไฟล์ต้องเขียนได้ และไฟล์ที่จะลบต้องย้ายชื่อได้ → ไม่งั้นยกเลิกทั้งหมด (ไม่เหลือผลครึ่ง ๆ กลาง ๆ)"""
    out_dir = Path(out_dir)
    preflight(out_dir)
    new = {p.relative_to(tmp).as_posix(): p for p in _outputs(tmp)}
    stale = [p for p in _outputs(out_dir) if p.relative_to(out_dir).as_posix() not in new]
    moved = []
    try:
        for p in stale:                                  # Windows: ไฟล์ที่เปิดค้างอยู่ย้ายชื่อ/ลบไม่ได้ → รู้ก่อนเขียนอะไร
            q = p.with_name(p.name + '.stale')
            os.replace(p, q)
            moved.append((p, q))
    except OSError:
        for p, q in reversed(moved):
            os.replace(q, p)
        raise OutputLocked('\n'.join('  - %s' % p for p in stale))
    for relp, src in sorted(new.items()):
        dst = out_dir / relp
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    for _, q in moved:
        try:
            q.unlink()
        except OSError:
            pass


def build(data_dir, out_dir, include_demo=False):
    """สร้างผลลัพธ์ทั้งหมดในโฟลเดอร์ชั่วคราวก่อน แล้วค่อยย้ายเข้า out_dir ตอนสำเร็จเท่านั้น
    → ถ้าโปรแกรมล้มกลางทาง (ไฟล์ข้อมูลแปลก, บั๊ก) ผลเดิมใน out_dir ยังอยู่ครบ ไม่เหลือครึ่ง ๆ กลาง ๆ"""
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    preflight(out_dir)
    tmp = Path(tempfile.mkdtemp(prefix='gantry_report_'))
    try:
        res = _build_into(data_dir, tmp, include_demo)
        out_dir.mkdir(parents=True, exist_ok=True)
        swap_in(tmp, out_dir)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return res


def _build_into(data_dir, out_dir, include_demo=False):
    tdir, fdir = out_dir / 'tables', out_dir / 'figures'
    for dd in (out_dir, tdir, fdir):
        dd.mkdir(parents=True, exist_ok=True)
    setup_fonts()
    ds = gd.load_all(data_dir, include_demo=include_demo)
    R = ds.runs
    base = data_dir.parent
    M = R[R['in_main']].copy() if len(R) else R.copy()
    M['fw'] = M['firmware_b1'].map(lambda x: gd.family(x) or '(ไม่ระบุ)') if len(M) else []   # คีย์จัดกลุ่มเมื่อมีป้ายเฟิร์มแวร์มากกว่า 1 แบบ (ดู group_keys)
    M = add_angle_groups(M)
    legacy = R[(R['source_kind'] == 'legacy') | R['era'].isin(gd.SIDE_ERAS)].copy() if len(R) else R.copy()
    fw_split = len(set(M['fw'])) > 1
    chk, qual, phys = run_trace_checks(R, base) if len(R) else (pd.DataFrame(columns=CHK_COLS), pd.DataFrame(columns=['uid']),
                                                                 pd.DataFrame(columns=PHYS_COLS))
    good = set()
    if len(qual) and 'n_samples' in qual.columns:
        qq = qual[qual['n_samples'].notna() & (qual['n_samples'] >= 3)]
        if 'segments' in qq.columns:
            qq = qq[(qq['segments'].fillna(1) <= 1) & (qq['error'].fillna('') == '')]
        good = set(qq['uid'])
    inv_rows = []
    for _, r in R.iterrows() if len(R) else []:
        for c in mt.row_invariants(r):
            inv_rows.append(dict(uid=r['uid'], era=r['era'], source_kind=r['source_kind'], test_group=r['test_group'],
                                 anti_sway=r['anti_sway'], end_reason_name=r['end_reason_name'], **c))
    INV = pd.DataFrame(inv_rows, columns=INV_COLS) if inv_rows else pd.DataFrame(columns=INV_COLS)
    S = {k: web_summary(M, k, fw_split) for k in KINDS}
    ST = {k: stats_rows(M, k, fw_split, 'main') for k in KINDS}
    figs, fig_err = {}, []

    def fig_try(name, fn, *a):
        try:
            return fn(*a)
        except Exception as e:                           # noqa: BLE001 — รูปพัง 1 รูปไม่ควรทำให้ทั้งรายงานล้ม
            fig_err.append('สร้างรูป %s ไม่ได้ (%s: %s)' % (name, type(e).__name__, str(e)[:100]))
            plt.close('all')
            return None
    for k in KINDS:
        d = M[M['test_group'] == KINDS[k]['group']]
        if len(d) and fig_try('fig_%s' % KINDS[k]['group'], fig_kind, d, k, fdir / ('fig_%s.png' % KINDS[k]['group'])):
            figs[k] = 'figures/fig_%s.png' % KINDS[k]['group']
        if k in ('still', 'damp') and len(d):
            pr = fig_try('trace example', fig_trace_pair, d, base, k, fdir / ('fig_trace_example_%s.png' % KINDS[k]['group']), good)
            if pr:
                figs[k + '_trace'] = ('figures/fig_trace_example_%s.png' % KINDS[k]['group'], pr)
    chk_main = chk[chk['in_main'] == True] if len(chk) else chk  # noqa: E712
    if len(chk) and fig_try('fig_crosscheck', fig_crosscheck, chk, fdir / 'fig_crosscheck.png'):
        figs['cross'] = 'figures/fig_crosscheck.png'
    if len(phys) and fig_try('fig_physics', fig_physics, phys, R, base, fdir / 'fig_physics.png'):
        figs['phys'] = 'figures/fig_physics.png'
    LS = {}
    for era in sorted(set(legacy['era']), key=gd.era_order) if len(legacy) else []:
        Le = legacy[(legacy['era'] == era) & legacy['valid']]
        LS[era] = {k: web_summary(Le, k, by_thr=True) for k in KINDS}
    if len(legacy) and fig_try('fig_legacy_history', fig_legacy, legacy, fdir / 'fig_legacy_history.png'):
        figs['legacy'] = 'figures/fig_legacy_history.png'
    FR = completion_table(R, include_demo)

    # ---- tables
    write_csv(R.copy(), tdir / 'all_runs.csv', gd.FRAME_COLS)
    for k, name in (('still', 'summary_shuttle.csv'), ('swung', 'summary_swung.csv'), ('damp', 'summary_damp.csv')):
        cols = (['fw'] if fw_split else []) + SUMMARY_COLS[k]
        write_csv(pd.DataFrame(summary_csv_rows(S[k], k)), tdir / name, cols)
    st_all = [{k_: v_ for k_, v_ in r.items() if k_ not in ('key', 'keys')} for k in KINDS for r in ST[k]]
    write_csv(pd.DataFrame(st_all), tdir / 'stats_comparisons.csv', STATS_COLS)
    write_csv(pd.DataFrame(FR), tdir / 'completion.csv', FR_COLS)
    write_csv(chk.copy(), tdir / 'trace_check.csv', CHK_COLS)
    write_csv(INV.copy(), tdir / 'row_checks.csv', INV_COLS)
    qcols = ['uid', 'time_local', 'test_group', 'anti_sway', 'mass_g', 'rope_mm', 'in_main', 'source_kind', 'n_samples',
             't_first_s', 't_last_s', 'dt_median_s', 'n_gaps', 'max_gap_s', 'lost_samples', 'coverage_pct', 'state_order_ok',
             'legs_seen', 'rows_json', 'duration_json', 'file_matches_json', 'partial_start', 'late_start', 'segments', 'hold_inferred',
             'x_vs_intv_rms_mm', 'x_vs_intv_max_mm', 'v_vs_a_median_abs', 'th_vs_om_rel_rms', 'n_checked', 'n_ok', 'n_bad', 'error']
    write_csv(qual.copy(), tdir / 'trace_quality.csv', qcols)
    write_csv(phys.copy(), tdir / 'physics_check.csv', PHYS_COLS)
    leg_rows = []
    for era, d in LS.items():
        for k in KINDS:
            for r in summary_csv_rows(d[k], k):
                leg_rows.append(dict(era=era, test=k, **r))
    lcols = ['era', 'test', 'mass_g', 'rope_mm', 'trips', 'thr_values', 'n_off', 'n_on', 'mm_off', 'mm_on', 'reduction_pct', 'ma_off',
             'ma_on', 'settle_off', 'settle_on', 'total_off', 'total_on', 'a0_off', 'a0_on', 'still_at_off', 'still_at_on',
             'start_off', 'start_on', 'overshoot_on', 'faster_x', 'estimated_off', 'estimated_on', 'thr_values', 'note']
    write_csv(pd.DataFrame(leg_rows), tdir / 'legacy_summary.csv', lcols)
    era_rows = []
    for era in sorted(set(R['era']), key=gd.era_order) if len(R) else []:
        g = R[R['era'] == era]
        era_rows.append(dict(era=era, label=gd.era_label(era), comparable_with_final=gd.ERAS.get(era, ('', '', '', ''))[2],
                             runs=len(g), valid=int(g['valid'].sum()), first_local=ep_range(g)[0], last_local=ep_range(g)[1],
                             files=';'.join(sorted(set(g['legacy_file'].dropna()))), why=gd.ERAS.get(era, ('', '', '', ''))[3]))
    write_csv(pd.DataFrame(era_rows), tdir / 'eras.csv',
              ['era', 'label', 'comparable_with_final', 'runs', 'valid', 'first_local', 'last_local', 'files', 'why'])
    man = pd.DataFrame(ds.manifest, columns=['path', 'bytes', 'sha256'])
    write_csv(man, tdir / 'input_manifest.csv', ['path', 'bytes', 'sha256'])
    inv = []
    if len(R):
        for (src, era, tg, m, r_, md), g in R.groupby(['source_kind', 'era', 'test_group', 'mass_g', 'rope_mm', 'anti_sway'],
                                                      dropna=False, sort=True):
            inv.append(dict(source_kind=src, era=era, test_group=tg, mass_g=m, rope_mm=r_, anti_sway=md, runs=len(g),
                            valid=int(g['valid'].sum()), in_main=int(g['in_main'].sum()), with_trace=int(g['has_trace'].sum()),
                            excluded=int(g['excluded'].sum())))
    write_csv(pd.DataFrame(inv), tdir / 'inventory.csv',
              ['source_kind', 'era', 'test_group', 'mass_g', 'rope_mm', 'anti_sway', 'runs', 'valid', 'in_main', 'with_trace', 'excluded'])

    # ---- REPORT.md
    man_fp = fingerprint_lines('%s\t%d\t%s' % m for m in ds.manifest)
    rep = report_md(ds, R, M, legacy, S, ST, LS, chk, chk_main, qual, phys, figs, fw_split, man_fp, data_dir, include_demo, INV,
                    FR, fig_err)
    (out_dir / 'REPORT.md').write_text(rep, encoding='utf-8', newline='\n')
    return ds, R, M


FR_COLS = ['test', 'cond', 'mass_g', 'rope_mm', 'trips', 'anti_sway', 'runs', 'valid', 'excluded', 'ok', 'timeout', 'user_stop',
           'soft_limit', 'sensor', 'not_still', 'limit_switch', 'other']
FAIL_KEYS = ['user_stop', 'soft_limit', 'sensor', 'not_still', 'limit_switch', 'other']


def completion_table(R, include_demo):
    """จำนวนรอบที่จบครบ/ไม่ครบ ต่อเงื่อนไข × ระบบ ของข้อมูลยุคหลัก (final) รวมรอบที่จบแบบใช้เทียบไม่ได้
    เพราะ "ชนขอบ" และ "เซนเซอร์ (แกว่งโต)" เกิดได้กับระบบ ON เท่านั้น = ความล้มเหลวของระบบ ON → ต้องรายงานเป็นอัตรา ไม่ใช่ตัดทิ้งเงียบ ๆ"""
    rows = []
    if not len(R):
        return rows
    F = R[(R['era'] == 'final') & (R['test_group'] != 'move')]
    if not include_demo:
        F = F[~F['demo']]
    for kind in KINDS:
        d = F[F['test_group'] == KINDS[kind]['group']]
        keys, uniq = group_keys(d, kind, False)
        for key in uniq:
            g = d[_match(d, keys, key)]
            for md, lab in ((0, 'OFF'), (1, 'ON')):
                s = g[g['mode'] == md]
                if not len(s):
                    continue
                ne = s[~s['excluded']]
                r = dict(test=kind, cond=cond_label(key, keys), anti_sway=lab, runs=len(s), valid=int(s['valid'].sum()),
                         excluded=int(s['excluded'].sum()))
                for k, v in zip(keys, key):
                    r[k] = v
                names = ne['end_reason_name'].fillna('other')
                for k in ('ok', 'timeout') + tuple(FAIL_KEYS[:-1]):
                    r[k] = int((names == k).sum())
                r['other'] = int((~names.isin(gd.END_NAMES)).sum())
                rows.append(r)
    return rows


def fail_txt(r):
    """'ชนขอบ 2, เซนเซอร์ 1' จากแถวของ completion_table (ไม่นับรอบที่ตัดออกด้วยมือ — บอกแยกด้วย excl_txt)"""
    return ', '.join('%s %d' % (gd.END_TH[gd.END_NAMES.index(k)] if k in gd.END_NAMES else 'อื่น ๆ', r[k]) for k in FAIL_KEYS if r.get(k))


def excl_txt(r):
    return (' · ตัดออกด้วยมือ %d รอบ (ไม่นับ)' % r['excluded']) if r.get('excluded') else ''


def start_amp_pair(M, kind, keys, key):
    """มุมเริ่มเฉลี่ย OFF / ON ของกลุ่ม (damp: แกว่งตอนเริ่ม = max_swing_moving · swung: start_amp) → (off, on)"""
    if kind not in ('damp', 'swung'):
        return NAN, NAN
    d = _rows_for(M, kind)
    g = d[_match(d, keys, key)] if len(d) else d
    col = 'max_swing_moving_deg' if kind == 'damp' else 'start_amp_deg'
    return _mean(g[g['mode'] == 0], col), _mean(g[g['mode'] == 1], col)


def balance_txt(a0o, a0c):
    if not (fin(a0o) and fin(a0c)):
        return ''
    t = ' (เริ่ม OFF %s° / ON %s°' % (js_fixed(a0o, 1), js_fixed(a0c, 1))
    if max(a0o, a0c) > 0 and abs(a0o - a0c) / max(a0o, a0c) > 0.2:
        t += ' · ⚠️ มุมเริ่มต่างกัน > 20% เทียบตรง ๆ ไม่แฟร์ — เวลาหายแกว่งเองขึ้นกับ ln(มุมเริ่ม/thr)'
    return t + ')'


def report_md(ds, R, M, legacy, S, ST, LS, chk, chk_main, qual, phys, figs, fw_split, man_fp, data_dir, include_demo, INV,
              FR, fig_err):
    L = []
    w = L.append
    nmain = len(M)
    w('# รายงานผลการทดลองเครนกันแกว่ง (Anti-Sway) — สร้างอัตโนมัติ')
    w('')
    w('> ไฟล์นี้สร้างจากข้อมูลใน `%s` ด้วยคำสั่ง `python analysis/make_report.py` '
      '(GitHub Actions รันซ้ำบนเครื่องสะอาดเมื่อ `data/`, `analysis/` หรือ `results/` เปลี่ยน)  ' % data_label(data_dir))
    w('> **อย่าแก้ไฟล์นี้ด้วยมือ** เพราะรอบหน้าจะถูกเขียนทับ · ตารางตัวเลขทั้งหมดอยู่ใน `tables/` (เปิดด้วย Excel ได้)  ')
    w('> ชุดข้อมูลที่ใช้: %d ไฟล์ · ลายนิ้วมือข้อมูล `sha256:%s` (รายชื่อไฟล์ + sha256 ทุกไฟล์: `tables/input_manifest.csv`) · '
      'โค้ดวิเคราะห์ + requirements `sha256:%s`  ' % (len(ds.manifest), man_fp[:16], code_fingerprint()[:16]))
    w('> สร้างด้วย %s — ข้อมูลเดิม + โค้ดเดิม + เวอร์ชันไลบรารีเดิม → ตาราง/ตัวเลขเดิมทุกตัว (รูป PNG อาจต่างระดับไบต์ถ้าเวอร์ชันต่าง)'
      % versions_line())
    w('')
    if include_demo:
        w('> ⚠️ **รายงานนี้รวมข้อมูลจำลอง (demo) — ใช้ทดสอบโปรแกรมเท่านั้น ห้ามเอาตัวเลขไปใช้ในเล่ม**')
        w('')
    w('หัวข้อ: 0 สรุปสั้น · 1 ข้อมูลที่มี · 2 ไป-กลับเริ่มจากนิ่ง · 3 ไป-กลับออกตัวตอนแกว่ง · 4 แกว่งแล้วสั่งหยุดอยู่กับที่ · '
      '5 ตรวจความสอดคล้องของตัวเลข · 6 ตรวจกับฟิสิกส์ · 7 ข้อมูลเก่า + รอบที่ไม่ทราบเฟิร์มแวร์ · 8 วิธีสร้างซ้ำ + คำอธิบายสัญลักษณ์')
    w('')

    # ---------------- 0
    w('## 0. สรุปสั้น (คำนวณจากตัวเลขจริงในข้อมูลเท่านั้น)')
    w('')
    if ds.exclusions_problem:
        w('- ⚠️ **ไม่ได้ใช้รายการตัดรอบ (exclusions) เลย:** %s → รอบที่ตั้งใจตัดออกยังปนอยู่ในตัวเลขทุกตารางของรายงานนี้' % ds.exclusions_problem)
    if ds.legacy_hash_bad:
        w('- ⚠️ **ไฟล์ข้อมูลเก่าถูกแก้/บันทึกใหม่** (sha256 ไม่ตรงกับที่บันทึกไว้): %s → แถวของไฟล์นี้ถูกจัดเป็นยุค "ไม่รู้"'
          % ', '.join('`%s`' % f for f in ds.legacy_hash_bad))
    if not len(R):
        w('- ยังไม่มีข้อมูลการทดลองเลยใน `%s` → ทดลองแล้วกดส่งขึ้น GitHub จากหน้าเว็บ (Code_16 ขึ้นไป) หรือดับเบิลคลิก `UPLOAD_DATA.bat`' % data_label(data_dir))
    elif not nmain:
        w('- **ยังไม่มีผลการทดลองหลัก** (ไฟล์รอบใน `data/runs/` ที่บันทึกผ่านเว็บ Code_16 ขึ้นไป พร้อมป้ายเฟิร์มแวร์ตอนเริ่มรอบ) '
          '→ ตารางหลักหัวข้อ 2–4 ยังว่าง')
    else:
        tr_n = int(M['has_trace'].sum())
        a_, b_ = ep_range(M)
        w('- ข้อมูลหลัก %d รอบ (valid · บันทึกผ่านเว็บ Code_16 ขึ้นไป พร้อมป้ายเฟิร์มแวร์ตอนเริ่มรอบ: %s) ช่วง %s → %s · มีกราฟรายรอบ %d รอบ'
          % (nmain, ', '.join('`%s`' % x for x in sorted(set(M['firmware_b1'].dropna()))), a_, b_, tr_n))
    for k, metric, word in (('still', 'max_swing_moving_deg', 'แกว่งสูงสุดตอนวิ่ง'), ('still', 'total_s', 'เวลารวมออกตัว→นิ่ง'),
                            ('swung', 'still_at_s', 'หยุดแกว่งที่'), ('damp', 'settle_s', 'เวลาจนนิ่ง')):
        for r in ST[k]:
            if r['metric'] != metric or not (r['n_off'] and r['n_on']):
                continue
            u = r['unit']
            d = dec_for(u, r['mean_off'])
            est = '~' if (r['estimated_off'] or r['estimated_on']) else ''
            sp = '' if u == '°' else ' '
            txt = '- **%s · %s**: %s OFF %s%s%s%s → ON %s%s%s%s (n = %d/%d)' % (
                KINDS[k]['title'], r['cond'], word, r['estimated_off'], js_fixed(r['mean_off'], d), sp, u,
                r['estimated_on'], js_fixed(r['mean_on'], dec_for(u, r['mean_on'])), sp, u, r['n_off'], r['n_on'])
            txt += balance_txt(*start_amp_pair(M, k, r['keys'], r['key']))
            if metric in RATIO_METRICS and fin(r['ratio']):
                txt += ' · เร็วขึ้น %s%s เท่า' % (est, js_fixed(r['ratio'], 1 if r['ratio'] < 10 else 0))
            elif fin(r['pct_red']):
                txt += ' · ลดลง %s%%' % js_fixed(r['pct_red'], 0)
            if fin(r['p']):
                txt += ' · p < 0.001' if r['p'] < 0.001 else ' · p = %s' % js_fixed(r['p'], 3)
            elif r['welch_why'] == EST_WHY:
                txt += ' · p: – (มีค่าประมาณ ~ = รอบที่หมดเวลาก่อนนิ่งเป็นค่าคาดการณ์/ไม่มีค่า → ใช้ t-test ไม่ได้ ดูแค่ค่าเฉลี่ยคร่าว ๆ)'
            else:
                txt += ' · p: – (%s)' % (r['welch_why'] or 'n<2')
            if r.get('mix_note'):
                txt += ' · ⚠️ ค่าตั้งปนในกลุ่ม: %s' % r['mix_note']
            w(txt)
    if FR:
        for md in ('OFF', 'ON'):
            xs = [x for x in FR if x['anti_sway'] == md]
            if not xs:
                continue
            tot = sum(x['runs'] - x['excluded'] for x in xs)
            val = sum(x['valid'] for x in xs)
            agg = {k: sum(x.get(k, 0) for x in xs) for k in FAIL_KEYS}
            agg['excluded'] = sum(x['excluded'] for x in xs)
            ft = fail_txt(agg)
            w('- จบครบ (นิ่งแล้ว/หมดเวลา) ฝั่ง **%s**: %d/%d รอบของข้อมูลหลัก%s%s' % (md, val, tot, (' · ไม่ครบ: ' + ft) if ft else '',
                                                                              excl_txt(agg)))
        if any(x['anti_sway'] == 'ON' and (x.get('soft_limit') or x.get('sensor')) for x in FR):
            w('  - "ชนขอบ" และ "เซนเซอร์ (แกว่งโตเอง)" เกิดได้กับระบบ ON เท่านั้น = **ความล้มเหลวของระบบ ON** → ต้องรายงานอัตรานี้คู่กับตาราง '
              '(ตารางค่าเฉลี่ยใช้เฉพาะรอบที่จบครบ) · แยกตามเงื่อนไขในหัวข้อ 2–4')
    if len(chk_main):
        full = chk_main[~chk_main['partial_start'].astype(bool)]
        part = chk_main[chk_main['partial_start'].astype(bool)]

        def cnt(c):
            okc = c['ok'].astype(object)
            return int((okc == True).sum()), int((okc == False).sum()), int(c['one_sided'].astype(bool).sum())  # noqa: E712
        if len(full):
            o_, b_, s_ = cnt(full)
            w('- ตัวเลขสรุปของบอร์ด vs ข้อมูลรายจุด (telemetry) ของบอร์ดเอง %d รอบที่กราฟครบตั้งแต่ออกตัว: ตรง %d/%d ช่อง%s%s · '
              'เป็นการเช็กความสอดคล้อง (จับบั๊กการสรุป/ส่ง/ปัดเลขได้) ไม่ใช่การวัดซ้ำด้วยเซนเซอร์อิสระ'
              % (full['uid'].nunique(), o_, o_ + b_, (' (เช็กได้แค่ขอบล่าง %d ช่อง)' % s_) if s_ else '',
                 '' if not b_ else ' · **ไม่ตรง %d ช่อง ดูหัวข้อ 5**' % b_))
        if len(part):
            o_, b_, s_ = cnt(part)
            w('  - กราฟที่เริ่มกลางรอบ (เปิด/รีโหลดหน้าเว็บระหว่างทดลอง) %d รอบ แยกนับ: ตรง %d/%d ช่อง (ช่องที่ต้องเห็นต้นรอบ = เช็กไม่ได้/เช็กแค่ขอบล่าง)%s'
              % (part['uid'].nunique(), o_, o_ + b_, '' if not b_ else ' · **ไม่ตรง %d ช่อง**' % b_))
    pm = phys[(phys['in_main'] == True) & phys['L_eff_mm'].notna() & (phys['mode'] == 0)] if len(phys) else phys  # noqa: E712
    if len(pm):
        dT = ((pm['T_board_model_s'] / pm['T0_s'] - 1) * 100).abs()
        w('- ฟิสิกส์ (รอบ OFF ที่มีช่วงแกว่งอิสระ %d รอบ): คาบที่บอร์ดใช้ในโมเดลต่างจากคาบที่วัดได้เฉลี่ย %s%% '
          '· ความยาวเทียบเท่า L_eff ต่างจาก "เชือก + 5 mm" เฉลี่ย %s%% (เป็นแค่ค่าอ้างอิงหยาบ ดูหัวข้อ 6) · '
          'เช็กเหล่านี้ยืนยันจังหวะ/คาบ/ความหน่วง ไม่ได้ยืนยันขนาดมุม'
          % (len(pm), js_fixed(dT.mean(), 2), js_fixed(((pm['L_eff_mm'] / pm['L_rope_plus5_mm'] - 1) * 100).mean(), 1)))
    pk = phys[(phys['in_main'] == True) & phys['kick_scale'].notna()] if len(phys) else phys  # noqa: E712
    if len(pk):
        w('- สเกลมุม (เช็กที่ไวต่อขนาด/เครื่องหมายของมุม): รอบ OFF ไป-กลับเริ่มนิ่ง %d รอบ ฟิตมุมที่บันทึกกับการตอบสนองทางฟิสิกส์ต่อการเร่งของรถ '
          'ได้สเกล %s (ช่วง %s–%s · 1 = ขนาดและเครื่องหมายตรงฟิสิกส์ · คลาดได้ ~±5%% เพราะไม่รู้จุดศูนย์กลางมวลจริง) · '
          'ไม่ใช่การสอบเทียบอิสระ (มุมมาจาก observer ที่ใช้โมเดลคล้ายกัน)'
          % (len(pk), js_fixed(pk['kick_scale'].mean(), 2), js_fixed(pk['kick_scale'].min(), 2), js_fixed(pk['kick_scale'].max(), 2)))
    lg_only = legacy[legacy['era'].isin(gd.LEGACY_ERAS)] if len(legacy) else legacy
    unk = legacy[legacy['era'] == 'unknown_fw'] if len(legacy) else legacy
    if len(lg_only):
        a_, b_ = ep_range(lg_only)
        w('- ข้อมูลเก่า (legacy) %d แถว จาก %d ไฟล์ (valid %d) ช่วง %s → %s · **แสดงแยกในหัวข้อ 7 เท่านั้น ไม่ได้ปนในตารางหลัก** '
          '(มุม/ตัวคุม/เกณฑ์ต่างยุคกัน) · ตัวอย่างจากข้อมูลเก่า (บางกลุ่มมุมเริ่มต่างกันมาก เทียบตรง ๆ ไม่ได้):'
          % (len(lg_only), lg_only['legacy_file'].nunique(), int(lg_only['valid'].sum()), a_, b_))
        for era, d in LS.items():
            for r in d['damp'] if era in gd.LEGACY_ERAS else []:
                if r['n_off'] and r['n_on'] and fin(r['settle_off']) and fin(r['settle_on']):
                    g_ = legacy[(legacy['era'] == era) & legacy['valid'] & (legacy['test_group'] == 'damp')]
                    g_ = g_[_match(g_, r['keys'], r['key'])]
                    cav = sorted(set(gd.LEGACY_FILES.get(f, {}).get('label_caveat', '') for f in g_['legacy_file'].dropna()) - {''})
                    w('  - legacy %s · หยุดแกว่งอยู่กับที่ %s: เวลาจนนิ่ง OFF %s%s s → ON %s%s s (n = %d/%d)%s%s — ใช้เป็นประวัติ ไม่ใช่ผลหลัก'
                      % (era, r['cond'], '~' if r['est_off'] else '', js_fixed(r['settle_off'], 1), '~' if r['est_on'] else '',
                         js_fixed(r['settle_on'], 2), r['n_off'], r['n_on'], balance_txt(r.get('start_off'), r.get('start_on')),
                         (' · ' + ' · '.join(cav)) if cav else ''))
    if len(unk):
        w('- รอบที่ไม่ทราบเวอร์ชันเฟิร์มแวร์ %d รอบ (valid %d) · แสดงแยกในหัวข้อ 7 ไม่ปนตารางหลัก' % (len(unk), int(unk['valid'].sum())))
    # ---- สิ่งที่ยังขาด (บอกตรง ๆ ว่าตารางไหนยังทำไม่ได้ เพราะอะไร)
    miss = []
    if ds.counts.get('run_json', 0) == 0:
        miss.append('ยังไม่มีไฟล์ผลรายรอบ `data/runs/*.json` จากเว็บ Code_16 ขึ้นไป → ยังไม่มีข้อมูลหลัก')
    if nmain and int(M['has_trace'].sum()) == 0:
        miss.append('ข้อมูลหลักยังไม่มีกราฟรายรอบเลย → หัวข้อ 5.2 และ 6 ยังว่าง (ต้องเปิดหน้าเว็บค้างไว้ตอนทดลอง)')
    for k in ('still', 'swung', 'damp'):
        for r in S[k]:
            if not r['n_off'] or not r['n_on']:
                miss.append('%s · %s: มีแต่ %s (%d รอบ) → ต้องทำฝั่ง %s ในเงื่อนไขเดียวกันถึงจะเทียบได้'
                            % (KINDS[k]['title'], r['cond'], 'ON' if not r['n_off'] else 'OFF', r['n_on'] or r['n_off'],
                               'OFF' if not r['n_off'] else 'ON'))
            elif r['n_off'] < 2 or r['n_on'] < 2:
                miss.append('%s · %s: OFF %d / ON %d รอบ → ต้องฝั่งละ ≥ 2 รอบถึงจะมี SD, ช่วงเชื่อมั่น และ p-value'
                            % (KINDS[k]['title'], r['cond'], r['n_off'], r['n_on']))
            elif r['n_off'] < 3 or r['n_on'] < 3:
                miss.append('%s · %s: OFF %d / ON %d รอบ → คำนวณได้แล้วแต่ช่วงเชื่อมั่นกว้างมาก แนะนำฝั่งละ ≥ 3–5 รอบ'
                            % (KINDS[k]['title'], r['cond'], r['n_off'], r['n_on']))
    if miss:
        w('- **สิ่งที่ยังขาด:**')
        for x in miss:
            w('  - ' + x)
    nex = int(R['excluded'].sum()) if len(R) else 0
    ninv = int((~R['valid'] & ~R['excluded']).sum()) if len(R) else 0
    if len(R):
        w('- คุณภาพข้อมูล: ตัดออกตาม `data/exclusions.csv` %d รอบ · จบแบบใช้เทียบไม่ได้ (STOP/ชนขอบ/เซนเซอร์/ชนลิมิต ฯลฯ) %d รอบ · คำเตือนตอนโหลด %d ข้อ'
          % (nex, ninv, len(ds.warnings) + len(fig_err)))
    w('')

    # ---------------- 1
    w('## 1. ข้อมูลที่มี')
    w('')
    L.extend(md_table(['แหล่ง', 'จำนวน'], [
        ['ไฟล์ข้อมูลทั้งหมด (csv/json)', len(ds.manifest)],
        ['ไฟล์ผลรายรอบ `data/runs/**.json` (ใช้แล้ว)', ds.counts.get('run_json', 0)],
        ['แถวใน `data/board/results.csv`', ds.counts.get('board_csv_rows', 0) if ds.board_csv_present else 'ไม่มีไฟล์'],
        ['…ในนั้นไม่มี .json → ใช้แถว CSV แทน', ds.counts.get('board_csv_only', 0)],
        ['แถวข้อมูลเก่า `data/legacy/*.csv`', ds.counts.get('legacy_rows', 0)],
        ['ข้อมูลจำลอง (demo) ที่ข้ามไป', '%d รอบ (%d ไฟล์/แถว)' % (ds.demo_dropped, ds.demo_files) if ds.demo_files else 0],
        ['รวมรอบไม่ซ้ำ (uid)', len(R)],
        ['…มีกราฟรายรอบ', int(R['has_trace'].sum()) if len(R) else 0],
        ['…valid (จบแบบ นิ่งแล้ว/หมดเวลา และไม่ได้ถูกตัด)', int(R['valid'].sum()) if len(R) else 0],
        ['…เข้าตารางหลัก (valid + มีป้ายเฟิร์มแวร์ตอนเริ่มรอบ)', nmain],
    ]))
    w('')
    w('### 1.1 ข้อมูลหลัก (เข้าตารางหัวข้อ 2–4)')
    w('')
    w('ความครอบคลุมตามแผนการทดลอง (จำนวนรอบ valid ของข้อมูลหลัก OFF / ON · ไป-กลับรวมทุกจำนวนรอบ):')
    w('')
    combos = [(m_, r_) for m_ in (100, 200, 500) for r_ in (150, 200, 250)]
    if nmain:
        combos += sorted({(float(a), float(b)) for a, b in zip(M['mass_g'], M['rope_mm'])} - {(float(a), float(b)) for a, b in combos})
    cov = []
    for m_, r_ in combos:
        cells = []
        for tg in ('shuttle_still', 'shuttle_swung', 'damp'):
            g_ = M[(M['test_group'] == tg) & (M['mass_g'] == m_) & (M['rope_mm'] == r_)] if nmain else M
            no_, nn_ = (int((g_['mode'] == 0).sum()), int((g_['mode'] == 1).sum())) if nmain else (0, 0)
            cells.append('%d / %d' % (no_, nn_) if (no_ or nn_) else '–')
        cov.append(['%s g' % js_num(m_), '%s cm' % js_num(r_ / 10.0)] + cells)
    L.extend(md_table(['มวล', 'เชือก', 'ไป-กลับ เริ่มนิ่ง', 'ไป-กลับ ออกตัวตอนแกว่ง', 'หยุดแกว่งอยู่กับที่'], cov))
    w('')
    if nmain:
        rows = []
        for (tg, m, r_, n_), g in M.groupby(['test_group', 'mass_g', 'rope_mm', 'trips'], sort=True):
            rows.append([{'shuttle_still': 'ไป-กลับ เริ่มนิ่ง', 'shuttle_swung': 'ไป-กลับ ออกตัวตอนแกว่ง', 'damp': 'หยุดแกว่งอยู่กับที่'}.get(tg, tg),
                         '%s g' % js_num(m), '%s cm' % js_num(r_ / 10.0), js_num(n_) if tg != 'damp' else '–',
                         int((g['mode'] == 0).sum()), int((g['mode'] == 1).sum()), int(g['has_trace'].sum()),
                         ', '.join(sorted(set(js_num(x) for x in g['thr_deg'].dropna())))])
        L.extend(md_table(['การทดลอง', 'มวล', 'เชือก', 'รอบไป-กลับ', 'OFF', 'ON', 'มีกราฟ', 'thr (°)'], rows))
        w('')
        fws = sorted(set(M['firmware_b1'].fillna('(ไม่ระบุ — มาจาก board CSV)')))
        webs = sorted(set(M['web_build'].fillna('(ไม่ระบุ)')))
        cs = M['config_source'].fillna('none').value_counts().to_dict()
        w('- ช่วงเวลา: %s → %s (เวลาไทย = เวลาที่บอร์ดบันทึกผล ≈ ตอนจบรอบ)' % ep_range(M))
        w('- ป้ายเฟิร์มแวร์ Board1: %s · เว็บ: %s · มีคำสั่ง+ค่าตั้งที่เบราว์เซอร์จำไว้ตอนเห็นรอบ (config_source = run_start) %d รอบ / ไม่มี %d รอบ'
          % (', '.join('`%s`' % x for x in fws), ', '.join('`%s`' % x for x in webs), cs.get('run_start', 0), sum(v for k, v in cs.items() if k != 'run_start')))
        if fw_split:
            w('- ⚠️ มีป้ายเฟิร์มแวร์มากกว่า 1 แบบ → ตารางหลักแยกตามเฟิร์มแวร์ด้วย (ไม่เอาต่างรุ่นมาเฉลี่ยรวมกัน)')
    else:
        w('ยังไม่มี — สิ่งที่ต้องมีเพื่อให้ตารางหลักมีตัวเลข: ทดลองด้วยเฟิร์มแวร์ final (Test_14 / Code_17) โดย **เปิดหน้าเว็บ Code_16 ขึ้นไป ค้างไว้ระหว่างทดลอง** '
          '(เว็บจะจำป้ายเฟิร์มแวร์ + คำสั่ง + ค่าตั้ง + กราฟของรอบนั้น) ทั้ง **ปิด (OFF)** และ **เปิด (ON)** ระบบ ในมวล/เชือก/จำนวนรอบเดียวกัน '
          'อย่างน้อยฝั่งละ 2 รอบ (ถึงจะมี SD/ช่วงเชื่อมั่น/p-value) แนะนำฝั่งละ ≥ 3–5 รอบ แล้วส่งขึ้น GitHub จากหน้าเว็บ หรือ `UPLOAD_DATA.bat`')
    w('')
    w('### 1.2 รอบที่ไม่ได้ใช้เทียบ (พร้อมเหตุผล แยก OFF / ON)')
    w('')
    if len(R):
        nm = R[~R['in_main']].copy()
        nm['why_'] = nm['not_main_reason'].map(lambda s: s.split(' (')[0] if s.startswith('ข้อมูลเก่า') else s)
        if len(nm):
            rows = []
            for why, g in nm.groupby('why_', sort=False):
                rows.append([why, int((g['mode'] == 0).sum()), int((g['mode'] == 1).sum()), len(g)])
            rows.sort(key=lambda x: (-x[3], x[0]))
            L.extend(md_table(['เหตุผล', 'OFF', 'ON', 'รวม'], rows))
        else:
            w('ไม่มี — ทุกรอบเข้าตารางหลัก')
        w('')
        ex = [x for x in ds.exclusions]
        if ex:
            w('ตัดออกด้วยมือ (`data/exclusions.csv` — ข้อมูลดิบยังอยู่ครบ):')
            w('')
            L.extend(md_table(['uid', 'เหตุผล', 'โดย', 'วันที่', 'เจอในข้อมูล'], [[u, r_, b, d, 'ใช่' if h else 'ไม่เจอ'] for u, r_, b, d, h in ex]))
            w('')
        if ds.fw_fixes:
            w('แก้ป้ายเฟิร์มแวร์ที่บันทึกมาผิด (`data/firmware_corrections.csv` — ไฟล์ดิบใน `data/runs/` ไม่ถูกแก้):')
            w('')
            L.extend(md_table(['uid', 'ป้ายเดิม', 'ป้ายที่ถูก', 'หลักฐาน', 'โดย', 'วันที่', 'ใช้แล้ว'],
                              [[u, o or '–', n, r_, b_, d, 'ใช่' if h else 'ไม่'] for u, o, n, r_, b_, d, h in ds.fw_fixes]))
            w('')
        bad = R[~R['valid'] & ~R['excluded'] & (R['era'] == 'final')]
        if len(bad):
            w('รอบหลักที่จบไม่ครบ (ไม่เข้าตารางค่าเฉลี่ย แต่ **นับเป็นอัตราความล้มเหลว** ในหัวข้อ 0 และ 2–4 · '
              'ชนขอบ/เซนเซอร์ = ระบบ ON ล้มเหลว · กด STOP = หยุดเอง · ชนลิมิต = มักเป็นมอเตอร์หลุดสเต็ป):')
            w('')
            L.extend(md_table(['uid', 'เวลา', 'การทดลอง', 'ระบบ', 'มวล/เชือก', 'จบเพราะ'],
                        [[r_['uid'], local_txt(r_['epoch']), r_['test_group'], r_['anti_sway'],
                          '%s g / %s mm' % (js_num(r_['mass_g']), js_num(r_['rope_mm'])),
                          gd.END_TH[int(r_['end_reason'])] if fin(r_['end_reason']) and int(r_['end_reason']) < 7 else r_['end_reason_name']]
                         for _, r_ in bad.iterrows()]))
            w('')
        oth = R[R['era'] == 'unknown_fw']
        if len(oth):
            w('รอบที่ **ไม่ทราบเวอร์ชันเฟิร์มแวร์** (ไม่มีป้ายที่บันทึกตอนเริ่มรอบ → ไม่เข้าตารางหลัก รายงานแยกในหัวข้อ 7):')
            w('')
            cnt2 = oth['era_note'].fillna('').value_counts()
            L.extend(md_table(['เหตุผล', 'จำนวน'], [[k, v] for k, v in sorted(cnt2.items(), key=lambda kv: (-kv[1], kv[0]))]))
            w('')
    else:
        w('–')
        w('')
    allw = list(ds.warnings) + list(fig_err)
    if allw:
        w('คำเตือนตอนโหลดข้อมูล/สร้างรูป (%d):' % len(allw))
        w('')
        for x in allw:
            w('- ' + x)
        w('')

    # ---------------- 2-4
    sec = {'still': '2', 'swung': '3', 'damp': '4'}
    intro = {
        'still': 'รถวิ่งไป-กลับจนสุดราง (A ↔ B) โดยลูกตุ้มนิ่งก่อนออกตัว · ค่าหลัก = **แกว่งสูงสุดตอนวิ่ง** (θmax) และ **เวลารวมออกตัว→นิ่ง**',
        'swung': 'สั่งให้ลูกตุ้มแกว่งก่อนแล้วกดวิ่งไป-กลับ (ออกตัวตอนแกว่ง ≥ 1.5°) · ค่าหลัก = **หยุดแกว่งที่** = วินาทีสุดท้ายที่ยังแกว่งเกินเกณฑ์ '
                 'นับจากออกตัว · ควรเช็กว่า "แกว่งตอนออกตัว" ของ OFF กับ ON พอ ๆ กัน ถึงจะเทียบกันได้แฟร์',
        'damp': 'สั่งให้แกว่งแล้วกด ② ให้หยุดอยู่กับที่ · OFF = รถจอดเฉย ๆ ปล่อยหายเอง (free decay) · ON = รถขยับดูดการแกว่ง · '
                'ค่าหลัก = **เวลาจนนิ่ง** นับจากตอนสั่ง · ฝั่ง OFF มักหมดเวลาก่อนนิ่ง → เป็นค่าประมาณ (~) · ควรเช็กว่ามุมเริ่มของ OFF กับ ON พอ ๆ กัน',
    }
    for k in ('still', 'swung', 'damp'):
        w('## %s. %s' % (sec[k], KINDS[k]['title']))
        w('')
        w(intro[k])
        w('')
        frk = [x for x in FR if x['test'] == k]
        if not S[k] and not frk:
            w('_ยังไม่มีข้อมูลหลักของการทดลองแบบนี้_ (ต้องมีรอบที่จบแบบนิ่งแล้ว/หมดเวลา และบันทึกผ่านเว็บ Code_16 ขึ้นไป พร้อมป้ายเฟิร์มแวร์ตอนเริ่มรอบ)')
            w('')
            continue
        if S[k]:
            w('**ตารางแบบหน้าเว็บ** (ค่าเฉลี่ย · สูตรและการจัดกลุ่มเหมือนตาราง "สรุป" ในหน้าเว็บทุกช่อง = แยกแค่ มวล·เชือก%s '
              'ไม่แยกตาม thr/hold/การเข้าจังหวะ → ถ้าในกลุ่มมีค่าตั้งปนกันจะบอกในช่องหมายเหตุ · ใช้รอบที่จบแบบ นิ่งแล้ว/หมดเวลา):'
              % ('·จำนวนรอบ' if k != 'damp' else ''))
            w('')
            L.extend(web_table_md(S[k], k, fw_split))
            w('')
        if frk:
            w('**จำนวนรอบที่จบครบ / ไม่ครบ** (ข้อมูลยุคหลักทั้งหมดของเงื่อนไขนั้น รวมรอบที่จบแบบใช้เทียบไม่ได้ · ตารางเต็ม `tables/completion.csv`):')
            w('')
            L.extend(md_table(['เงื่อนไข', 'ระบบ', 'จบครบ / ทั้งหมด', 'นิ่งแล้ว', 'หมดเวลา', 'ไม่ครบเพราะ'],
                              [[x['cond'], x['anti_sway'], '%d / %d' % (x['valid'], x['runs'] - x['excluded']), x['ok'], x['timeout'],
                                (fail_txt(x) or '–') + excl_txt(x)] for x in frk]))
            w('')
        if not S[k]:
            w('_ยังไม่มีรอบที่จบครบ (นิ่งแล้ว/หมดเวลา) ให้คำนวณค่าเฉลี่ย_')
            w('')
            continue
        w('**สถิติ OFF vs ON** (Welch t-test สองทาง · ลดลง % และ OFF/ON มีช่วงเชื่อมั่น 95% แบบ log-ratio t-interval (ค่าประมาณ) · '
          'Hedges g บวก = ON น้อยกว่า OFF · **จัดกลุ่มละเอียดกว่าตารางแรก**: ถ้าในข้อมูลมี มุมเริ่ม / thr / hold / การเข้าจังหวะ มากกว่า 1 ค่า '
          'จะแยกกลุ่มให้ เพราะเวลานิ่งขึ้นกับ thr/hold และ "เข้าจังหวะ" จงใจให้ OFF แกว่งแรงสุด):')
        w('')
        L.extend(stats_table_md(ST[k]))
        w('')
        notes = []
        if any(s['n_off'] < 2 or s['n_on'] < 2 for s in S[k]):
            notes.append('เงื่อนไขที่ฝั่งไหนมี n < 2 คำนวณ SD/ช่วงเชื่อมั่น/p-value ไม่ได้ (แสดง –)')
        if any(r['welch_why'] == EST_WHY for r in ST[k]):
            notes.append('~ = กลุ่มนั้นมีรอบที่หมดเวลาก่อนนิ่ง (เวลานิ่งเป็นค่าคาดการณ์จากฟิต exponential 2 จุดของบอร์ด หรือไม่มีค่า) → '
                         'ค่าเฉลี่ยเป็นค่าประมาณ และ **ไม่คำนวณ p-value/ช่วงเชื่อมั่น** ของค่าเวลานั้น (ข้อมูลถูกตัดตอน ไม่เข้าเงื่อนไข t-test) · '
                         'ถ้าจะทดสอบจริง ให้ตั้ง timeout ฝั่ง OFF ให้ยาวพอจนนิ่งเอง')
        mixed = sorted(set((r['cond'], r['mix_note']) for r in ST[k] if r.get('mix_note')))
        for cond_, mx in mixed:
            notes.append('⚠️ %s: ค่าตั้งปนกันในกลุ่ม — %s → ความต่าง OFF/ON อาจมาจากค่าตั้ง ไม่ใช่ระบบกันแกว่งอย่างเดียว' % (cond_, mx))
        if any(s['thr_mixed'] for s in S[k]):
            notes.append('⚠️ ตารางแบบหน้าเว็บมีเงื่อนไขที่ thr ไม่เท่ากัน → เวลานิ่ง/หยุดแกว่งในแถวนั้นเฉลี่ยข้าม thr (ตารางสถิติแยกให้แล้ว)')
        for n_ in notes:
            w('- ' + n_)
        if notes:
            w('')
        if k in figs:
            w('![%s](%s)' % (KINDS[k]['title'], figs[k]))
            w('')
        if k + '_trace' in figs:
            p_, (uo, uc) = figs[k + '_trace']
            w('ตัวอย่างกราฟรายรอบ (รอบ `%s` = OFF, `%s` = ON):' % (uo, uc))
            w('')
            w('![ตัวอย่างกราฟรายรอบ](%s)' % p_)
            w('')

    # ---------------- 5
    w('## 5. ตรวจความสอดคล้องของตัวเลข (cross-check)')
    w('')
    w('สองชั้น: 5.1 กฎภายในแถวผล (ทุกแถว) · 5.2 เทียบกับกราฟรายรอบ (เฉพาะรอบที่มีกราฟ) — ทั้งสองแบบ **จับบั๊กและการแก้ตัวเลขแบบไม่ระวังได้ '
      'แต่ไม่ใช่หลักฐานว่าไม่มีใครแก้ไฟล์** (แก้ให้สอดคล้องกันทั้งชุดก็ผ่านได้) · หลักฐานที่มาของข้อมูลจริง ๆ คือประวัติ commit ใน git '
      '(แก้แล้วจับได้ นับจากตอนที่ commit) + ลายนิ้วมือข้อมูลที่จดไว้ตอนส่งเล่ม')
    w('')
    w('### 5.1 ความสอดคล้องภายในแถว (ทุกแถว รวมข้อมูลเก่า ไม่ต้องมีกราฟ)')
    w('')
    w('เช็กกฎที่เฟิร์มแวร์รับประกันไว้ เช่น เวลารวม = เวลาวิ่ง + เวลารอนิ่ง · หยุดแกว่งอยู่กับที่ต้องมีเวลาวิ่ง 0 และมุมตอนวิ่ง = มุมตอนเริ่ม · '
      'รอบที่จบแบบอื่นต้องไม่มีเวลานิ่ง · ออกตัวตอนแกว่ง (swung) ⇔ แกว่งตอนออกตัว ≥ 1.5° · เปิดระบบ: แตะขอบ ⇔ จบแบบชนขอบ '
      '(ตารางเต็ม `tables/row_checks.csv`) · **กฎครอบแค่ความสัมพันธ์บางคู่** — ค่าอย่าง แกว่งสูงสุดของไป-กลับ, รถเลยปลาย, ความเร่งสูงสุด, '
      'v, a, มวล, เชือก, thr ไม่มีกฎให้เช็ก')
    w('')
    if not len(INV):
        w('_ยังไม่มีแถวให้เช็ก_')
        w('')
    else:
        rows = []
        for cname, gg in INV.groupby('check', sort=False):
            okk = gg['ok'].astype(bool)
            rows.append([cname, len(gg), int(okk.sum()), int((~okk).sum())])
        L.extend(md_table(['กฎ', 'แถวที่เช็ก', 'ผ่าน', 'ไม่ผ่าน'], rows))
        w('')
        badi = INV[~INV['ok'].astype(bool)]
        if len(badi):
            w('แถวที่ไม่ผ่าน (ควรตรวจดู/พิจารณาตัดออก):')
            w('')
            L.extend(md_table(['uid', 'ยุค', 'กฎ', 'ค่า'], [[b['uid'], b['era'], b['check'], b['detail']] for _, b in badi.head(40).iterrows()]))
            w('')
        else:
            w('ทุกแถว **ผ่านทุกกฎ** (%d แถว %d การเช็ก)' % (INV['uid'].nunique(), len(INV)))
            w('')
    w('### 5.2 ตัวเลขสรุปของบอร์ด เทียบกับกราฟรายรอบ (telemetry) ของบอร์ดเอง')
    w('')
    w('กราฟรายรอบคือจุด ~50 ครั้ง/วินาทีที่บอร์ดส่งมาระหว่างทดลอง (θ/ω จาก observer ของบอร์ด, x/v/a = ค่าที่สั่ง · ไม่มีค่าไจโรดิบ) '
      'เอามาคำนวณค่าในตารางผลใหม่ด้วยนิยามเดียวกับเฟิร์มแวร์ (`analysis/metrics.py`) แล้วเช็กว่าค่าที่บอร์ดสรุปไว้ "ตกอยู่ในช่วงที่ควรเป็น" ไหม '
      '· บอร์ดตัดสินทุก 2 ms แต่กราฟเก็บทุก 20 ms จึงได้เป็นช่วง [lo, hi] ไม่ใช่ค่าเดียว · ผ่าน = การสรุป/การส่ง/การปัดเลขของบอร์ดถูก '
      '(ไม่ได้บอกว่าเซนเซอร์แม่น)')
    w('')
    if not len(chk):
        w('_ยังไม่มีรอบที่มีกราฟรายรอบ_ — กราฟจะมีเฉพาะรอบที่เปิดหน้าเว็บค้างไว้ตอนทดลอง (เบราว์เซอร์เป็นคนเก็บ) แล้วส่งขึ้นพร้อมผล')
        w('')
    else:
        rows = []
        for f, g in chk.groupby('field', sort=False):
            okc = g['ok'].astype(object)
            nck = int(okc.notna().sum())
            nok = int((okc == True).sum())  # noqa: E712
            one = int(g['one_sided'].astype(bool).sum())
            nna = int(okc.isna().sum())
            two = okc.notna() & np.isfinite(g['hi'].astype(float)) & np.isfinite(g['lo'].astype(float)) & (f != 'max_accel_mms2') & \
                ~g['partial_start'].astype(bool) & ~g['one_sided'].astype(bool)
            dd = g.loc[two, 'diff'].abs()
            mx = js_fixed(dd.max(), 3) if len(dd) and dd.notna().any() else ('– (เช็กแค่ บอร์ด ≥ กราฟ)' if nck else '–')
            if f == 'end_timing':
                mx = '– (เช็กว่าเวลาจุดสุดท้ายของกราฟตรงกับเหตุที่จบ)'
            rows.append([mt.FIELD_TH.get(f, f), '`%s`' % f, nck, nok, nck - nok, one, nna, mx])
        L.extend(md_table(['ค่า', 'คอลัมน์', 'เช็กได้', 'ตรง', 'ไม่ตรง', 'ในนั้นเช็กแค่ขอบล่าง', 'เช็กไม่ได้ (กราฟไม่เห็นต้นรอบ ฯลฯ)',
                           'ต่างมากสุด |บอร์ด − กราฟ| (ช่องที่เช็กสองทาง · กราฟครบ)'], rows))
        w('')
        bad = chk[chk['ok'].astype(object) == False]  # noqa: E712
        if len(bad):
            w('ช่องที่ไม่ตรง (ดูทั้งหมดใน `tables/trace_check.csv`):')
            w('')
            L.extend(md_table(['uid', 'ค่า', 'บอร์ด', 'จากกราฟ', 'ช่วงที่ควรเป็น', 'หมายเหตุ'],
                        [[b['uid'], b['field_th'], js_fixed(b['board'], 3), js_fixed(b['trace'], 3),
                          '[%s, %s]' % (js_fixed(b['lo'], 3), js_fixed(b['hi'], 3)), b['note']] for _, b in bad.head(40).iterrows()]))
            w('')
            # ช่องที่ไม่ตรงเป็น "มุมตอนออกตัว" ล้วน ๆ (damp: max_swing_moving = start_amp) และบอร์ดสูงกว่ากราฟทุกช่อง → บอกสาเหตุที่รู้แล้ว
            #   เฟิร์มแวร์: ampDeg = √(θ² + (ω/wn)²) · ตอนเขย่า wn ไล่ตามคาบจริงตอนมุมกว้าง (ยาวกว่า) พอออกตัว wn กลับไปใช้คาบมุมเล็กที่วัดไว้
            sa = bad[(bad['field'] == 'start_amp_deg') | ((bad['field'] == 'max_swing_moving_deg') & bad['uid'].isin(bad.loc[bad['field'] == 'start_amp_deg', 'uid']))]
            r_ = (sa['board'].astype(float) / sa['trace'].astype(float) - 1) * 100
            if len(sa) == len(bad) and (r_ > 0).all():
                w('ช่องที่ไม่ตรงทั้งหมดเป็น **มุมตอนออกตัวของรอบที่สั่งแกว่งก่อน** (แบบหยุดแกว่งอยู่กับที่ "แกว่งสูงสุดตอนวิ่ง" = ค่าเดียวกัน) '
                  'บอร์ดสูงกว่ากราฟ %s–%s%% · สาเหตุ: ทั้งคู่คิดมุมจากความเร็วเชิงมุม ÷ ความถี่แกว่ง แต่ตอนเขย่าบอร์ดใช้ความถี่ที่ไล่ตามจริงขณะแกว่งกว้าง '
                  '(คาบยาวกว่า) ส่วนกราฟใช้ความถี่มุมเล็ก → เป็นความต่างของนิยาม เกิดเหมือนกันทั้ง OFF และ ON จึงแทบไม่กระทบการเทียบ OFF/ON '
                  'แต่ **อย่าอ้างมุมตอนออกตัวละเอียดกว่าช่วงนี้**' % (js_fixed(r_.min(), 0), js_fixed(r_.max(), 0)))
                w('')
        else:
            w('ทุกช่องที่เช็กได้ **ตรง** (ค่าบอร์ดอยู่ในช่วงที่คำนวณจากกราฟ)')
            w('')
        if len(qual) and 'n_samples' in qual.columns:
            q0 = qual[qual['n_samples'].notna()]
            multi = q0[q0['segments'] > 1]
            part = q0[(q0['segments'] <= 1) & q0['partial_start'].astype(bool)]
            q = q0[(q0['segments'] <= 1) & ~q0['partial_start'].astype(bool)]
            if len(q):
                w('คุณภาพกราฟ (%d รอบที่ครบตั้งแต่ออกตัว): ความครบของจุด (coverage) ต่ำสุด %s%% · มีช่วงขาด (> 30 ms) รวม %d ช่วง · '
                  'ขาดนานสุด %s s · x กับอินทิกรัลของ v ต่างกัน RMS ไม่เกิน %s mm (ตำแหน่งกับความเร็วในไฟล์สอดคล้องกันเอง) · '
                  'ลำดับ state ถูกทุกรอบ: %s'
                  % (len(q), js_fixed(q['coverage_pct'].min(), 1), int(q['n_gaps'].sum()), js_fixed(q['max_gap_s'].max(), 3),
                     js_fixed(q['x_vs_intv_rms_mm'].max(), 3), 'ใช่' if bool(q['state_order_ok'].all()) else 'ไม่ (ดู trace_quality.csv)'))
                w('')
            if len(part):
                w('กราฟที่เริ่มกลางรอบ (เปิด/รีโหลดหน้าเว็บระหว่างทดลอง) %d รอบ: ช่องที่ต้องเห็นต้นรอบ (แกว่งตอนออกตัว, damp: ระยะออกห่าง/ตำแหน่งคลาด) '
                  '= เช็กไม่ได้ · แกว่งสูงสุด/รถเลยปลาย/ความเร่ง = เช็กแค่ขอบล่าง — %s'
                  % (len(part), ', '.join('`%s`' % u for u in part['uid'])))
                w('')
            if len(multi):
                w('กราฟที่มีมากกว่า 1 ช่วง (t_s ย้อนกลับ = เบราว์เซอร์เอารอบใหม่ที่ Run# ซ้ำมาต่อในไฟล์เดียวกัน) %d รอบ: ไม่ได้ใช้เทียบ — %s'
                  % (len(multi), ', '.join('`%s`' % u for u in multi['uid'])))
                w('')
        if len(qual) and 'error' in qual.columns:
            qerr = qual[qual['error'].fillna('').astype(str).str.startswith(('อ่านกราฟไม่ได้', 'คำนวณจากกราฟไม่ได้'))]
            if len(qerr):
                w('กราฟที่อ่าน/คำนวณไม่ได้ %d ไฟล์ (ข้ามไป ไม่ทำให้รายงานล้ม): %s'
                  % (len(qerr), ', '.join('`%s` (%s)' % (u, e) for u, e in qerr[['uid', 'error']].itertuples(index=False))))
                w('')
        if 'cross' in figs:
            w('![cross-check](%s)' % figs['cross'])
            w('')
        w('หมายเหตุ: ตัวคำนวณซ้ำทดสอบกับตัวจำลองเฟิร์มแวร์ 500 Hz แบบ **ปิดระบบ (OFF)** 11 กรณีใน repo (`python analysis/metrics.py` '
          'ต้องผ่านทุกข้อ · โค้ดอ้างอิงเดียวกันผ่านการทดสอบ OFF 2,400 รอบในงานวิจัย แต่สคริปต์ชุดนั้นไม่ได้อยู่ใน repo) · '
          '**ฝั่งเปิดระบบ (ON) ไม่มีตัวจำลอง**: ช่วงของ ON มาจากการอ่านโค้ดเฟิร์มแวร์ + ตรวจกับกราฟ ON จริง 1 รอบระหว่างพัฒนา (ไม่อยู่ใน repo) · '
          '"แกว่งตอนออกตัว" ช่วงกว้างกว่าช่องอื่นเพราะจุดแรกของกราฟอยู่หลังออกตัว 0–18 ms · '
          'ความเร่งสูงสุดเกณฑ์ผ่านคือ "บอร์ด ≥ กราฟ" (บอร์ดสูงกว่ามาก = ยอดสั้น ๆ ที่กราฟ 50 Hz ไม่เห็น ไม่ถือว่าผิด) · '
          'ปลายราง A/B ใช้ค่าจากคำสั่งใน JSON (ไม่มี = เดาจากจุดจอดในกราฟ ซึ่งแม่นเฉพาะ OFF) · '
          'x/v/a ในไฟล์เป็นค่าที่สั่ง (นับสเต็ป) จึงจับมอเตอร์หลุดสเต็ปไม่ได้')
        if include_demo:
            w('')
            w('⚠️ ข้อมูลจำลอง (demo) มาจากตัวจำลองในหน้าเว็บ ไม่ใช่เฟิร์มแวร์จริง บางค่าตัวจำลองคำนวณต่างจากบอร์ดเล็กน้อย '
              'จึงอาจขึ้นว่าไม่ตรง — ใช้แค่ทดสอบโปรแกรม')
        w('')

    # ---------------- 6
    w('## 6. ตรวจกับฟิสิกส์')
    w('')
    w('ช่วงที่รถจอดนิ่ง (|v| ≤ 0.5 mm/s นาน ≥ 2 s) ลูกตุ้มแกว่งอิสระ → วัด **คาบ T** จากจุดตัดศูนย์ของ θ, แก้ผลมุมใหญ่ '
      'T0 = T·AGM(1, cos(A/2)), แล้วได้ **ความยาวเทียบเท่า** L_eff = g·(T0/2π)² (g = 9.81) · ความหน่วงจากการฟิต ln(แอมพลิจูด) '
      'เป็นเส้นตรง → λ, τ = 1/λ, ζ = λ/ωn (ωn จาก T0), log decrement δ = λ·T (ตรวจซ้ำด้วยยอดคลื่นทุกครึ่งคาบ)')
    w('')
    w('> **ข้อจำกัดสำคัญ:** คาบ, L_eff, λ, ζ และ ω0 ที่ถอดจากสูตรแอมพลิจูด **ไม่เปลี่ยนถ้ามุมทั้งรอบถูกคูณด้วยค่าคงที่หรือกลับเครื่องหมาย** → '
      'เช็กพวกนี้ยืนยันว่า "จังหวะ/คาบ/ความหน่วง" ของลูกตุ้มสมจริงและบอร์ดรู้คาบถูก แต่ **ยืนยันขนาดมุมไม่ได้** (ข้อมูลเก่ายุค v7/v8 '
      'เคยมีมุมที่ MPU เห็นแค่ ~50–73% ของจริง ซึ่งเช็กแบบนี้จับไม่ได้) · เช็กที่ไวต่อขนาด/เครื่องหมาย = "สเกลมุม" และ "ขีดจำกัด bang-bang" '
      'ข้างล่าง · สำหรับเล่ม แนะนำสอบเทียบมุมจากภายนอก 1 ครั้ง (วิดีโอ หรือดึงลูกตุ้มไปที่ระยะเบนที่วัดด้วยไม้บรรทัดแล้วเทียบมุม)')
    w('')
    if not len(phys):
        w('_ยังไม่มีกราฟรายรอบให้วิเคราะห์_')
        w('')
    else:
        fr = phys[phys['L_eff_mm'].notna()]
        frO = fr[fr['mode'] == 0]
        if len(fr):
            rows = []
            for _, p in fr.sort_values(['mass_g', 'rope_mm', 'time_local'], kind='mergesort').iterrows():
                rows.append([p['uid'], p['test_group'], p['anti_sway'], '%s g' % js_num(p['mass_g']), '%s mm' % js_num(p['rope_mm']),
                             int(p['n_periods']), js_fixed(p['T_s'], 4), js_fixed(p['A_mean_deg'], 2), js_fixed(p['L_eff_mm'], 1),
                             js_fixed(p['L_rope_plus5_mm'], 0), js_fixed(p['cal_Lf_mm'], 0),
                             js_fixed(p['T_board_model_s'], 4), js_fixed(p['zeta'], 4), js_fixed(p['tau_s'], 1),
                             js_fixed(p['lam_per_s'], 4) + ' / ' + js_fixed(p['lam_peaks_per_s'], 4)])
            L.extend(md_table(['uid', 'การทดลอง', 'ระบบ', 'มวล', 'เชือก', 'n คาบ', 'T (s)', 'A เฉลี่ย (°)', 'L_eff (mm)', 'เชือก+5',
                         'Lf ที่บอร์ดวัด (cal)', 'คาบในโมเดลบอร์ด (s)', 'ζ', 'τ (s)', 'λ ฟิต / λ ยอดคลื่น (1/s)'], rows))
            w('')
            w('- **คาบที่บอร์ดใช้ในโมเดล** (ถอดกลับจากสูตรแอมพลิจูด) ต่างจากคาบที่วัดได้เฉลี่ย %s%% → ถ้าต่างน้อย แปลว่าบอร์ดรู้คาบถูก '
              '(คาบนี้ใช้ตั้ง gain และจังหวะความเร็ว) — เช็กนี้มีความหมายที่สุดในกลุ่มนี้'
              % js_fixed(((fr['T_board_model_s'] / fr['T0_s'] - 1) * 100).mean(), 2))
            dl = (fr['L_eff_mm'] / fr['L_rope_plus5_mm'] - 1) * 100
            w('- L_eff เทียบ "เชือก + 5 mm": ต่างเฉลี่ย %s%% (ช่วง %s ถึง %s%%) · "เชือก + 5 mm" คือ **ค่าเริ่มต้นที่เฟิร์มแวร์เดาไว้ก่อนวัดชุดนั้นเอง** '
              '(COM_GUESS_MM) ไม่ใช่ความยาวจริง → ใช้เป็นค่าอ้างอิงหยาบเท่านั้น: L_eff ของจริงต่างได้เพราะ (1) จุดศูนย์กลางมวลของแต่ละก้อนไม่ได้อยู่ที่ปลายเชือก + 5 mm '
              '(2) ลวด/สาย MPU แข็งเหมือนสปริง ทำให้ก้อนเบา (100–200 g) แกว่งเร็วกว่าลูกตุ้มอุดมคติ → L_eff สั้นกว่าเชือกได้มาก '
              '(3) ก้อนมีขนาด (ลูกตุ้มจริง ไม่ใช่จุดมวล) · ที่ควรดูคือ L_eff ของมวล/เชือกเดียวกันต้องใกล้กันทุกรอบ'
              % (js_fixed(dl.mean(), 1), js_fixed(dl.min(), 1), js_fixed(dl.max(), 1)))
            if fr['cal_Lf_mm'].notna().any():
                w('- L_eff เทียบความยาวที่บอร์ดวัดเอง (cal Lf, มีใน %d รอบ): ต่างเฉลี่ย %s%%'
                  % (int(fr['cal_Lf_mm'].notna().sum()), js_fixed(((fr['L_eff_mm'] / fr['cal_Lf_mm'] - 1) * 100).mean(), 1)))
            w('')
        if len(frO):
            w('**ความหน่วงตามธรรมชาติ** (ปิดระบบเท่านั้น · แยกตามมวล × เชือก เพราะ τ ของก้อน 100 g กับ 500 g ต่างกันราว 10 เท่า):')
            w('')
            rows = []
            for (m, r_), g in frO.groupby(['mass_g', 'rope_mm'], sort=True):
                rows.append(['%s g' % js_num(m), '%s mm' % js_num(r_), len(g), js_fixed(g['T0_s'].mean(), 4), js_fixed(g['L_eff_mm'].mean(), 1),
                             js_fixed(g['zeta'].mean(), 4), js_fixed(g['tau_s'].mean(), 1),
                             js_fixed(((g['lam_per_s'] / g['lam_peaks_per_s'] - 1).abs() * 100).mean(), 1)])
            L.extend(md_table(['มวล', 'เชือก', 'n รอบ', 'T0 เฉลี่ย (s)', 'L_eff เฉลี่ย (mm)', 'ζ เฉลี่ย', 'τ เฉลี่ย (s)',
                               'λ เส้นแอมพลิจูด vs ยอดคลื่น ต่างเฉลี่ย (%)'], rows))
            w('')
        ai = phys[phys['amp_resid_rms_deg'].notna()]
        if len(ai):
            good = ai[(ai['amp_resid_rms_deg'] <= 0.002) & (ai['amp_resid_max_deg'] <= 0.005)]
            w('- **คอลัมน์ amp สอดคล้องกับ θ, ω**: `amp_deg` ต้องคำนวณกลับจาก `theta_deg`, `omega_dps` ได้ด้วยความถี่ ω0 ค่าเดียวทั้งรอบ '
              '(สูตรเดียวกับบอร์ด ใช้ได้กับเฟิร์มแวร์ v10 ขึ้นไป) · ตรงระดับทศนิยมที่พิมพ์ (RMS ≤ 0.002°, ต่างมากสุด ≤ 0.005°) %d/%d รอบ%s · '
              'เป็นเช็กความสอดคล้องของคอลัมน์ (ถ้าแก้ θ, ω, amp ให้สอดคล้องกันก็ยังผ่าน)'
              % (len(good), len(ai), '' if len(good) == len(ai) else ' · ไม่ตรง: ' + ', '.join(
                  '`%s` (RMS %s°, มากสุด %s°)' % (u, js_fixed(a_, 4), js_fixed(b_, 3))
                  for u, a_, b_ in ai.loc[~ai.index.isin(good.index), ['uid', 'amp_resid_rms_deg', 'amp_resid_max_deg']].itertuples(index=False))))
            w('')
        pk = phys[phys['kick_k'].notna()]
        if len(pk):
            rows = []
            for _, p in pk.sort_values(['mass_g', 'rope_mm', 'time_local'], kind='mergesort').iterrows():
                rows.append([p['uid'], '%s g' % js_num(p['mass_g']), '%s mm' % js_num(p['rope_mm']), js_fixed(p['kick_f_peak_deg'], 2),
                             js_fixed(p['kick_r2'], 4), js_fixed(p['kick_k'], 3), js_fixed(p['kick_L_eff_mm'], 1),
                             js_fixed(p['kick_k_expected'], 3), js_fixed(p['kick_scale'], 3)])
            w('**สเกลมุม** (เช็กที่ไวต่อขนาดและเครื่องหมายของมุม · รอบ OFF ไป-กลับที่ออกตัวจากนิ่ง): รถวิ่งตามโปรไฟล์ที่ไม่ขึ้นกับ θ '
              '→ ฟิต θ_บันทึก = k·(การตอบสนองของลูกตุ้มเชิงเส้นต่อความเร่งของรถจากคอลัมน์ v) + การแกว่งอิสระ + offset (คาบ/ความหน่วงฟิตไปพร้อมกัน) · '
              'ลวด/สาย MPU ที่แข็งทำให้ลูกตุ้มแกว่งเร็วกว่า √(g/l) แต่แรงจากการเร่งยังเป็น a/l → ต่อให้มุมถูกเป๊ะ k = L_eff/l '
              '(ก้อนเบาได้ k < 1 เป็นเรื่องปกติ) จึงรายงาน **สเกล = k·l/L_eff** (l ≈ เชือก + 5 mm) → **≈ 1 = ขนาดและเครื่องหมายของมุมสอดคล้องกับฟิสิกส์** · '
              '0.75 = มุมเล็กไป 25% · ติดลบ = เครื่องหมายกลับ · ข้อจำกัด: ไม่รู้จุดศูนย์กลางมวลจริง (CoM ±8 mm → สเกลคลาด ~±5%) และ θ ในไฟล์มาจาก '
              'observer ที่มีโมเดลลูกตุ้มช่วยประมาณ จึงไม่ใช่การสอบเทียบอิสระ 100%:')
            w('')
            L.extend(md_table(['uid', 'มวล', 'เชือก', 'การตอบสนองสูงสุด (°)', 'R² ฟิต', 'k', 'L_eff จากคาบที่ฟิต (mm)',
                               'k ที่ควรได้ = L_eff/(เชือก+5)', 'สเกล = k ÷ k ที่ควรได้'], rows))
            w('')
            if pk['kick_scale'].notna().any():
                w('- สเกลเฉลี่ย %s (ช่วง %s–%s, %d รอบ)' % (js_fixed(pk['kick_scale'].mean(), 3), js_fixed(pk['kick_scale'].min(), 3),
                                                         js_fixed(pk['kick_scale'].max(), 3), int(pk['kick_scale'].notna().sum())))
                w('')
        bb = phys[phys['fraction_of_limit'].notna()]
        if len(bb):
            nb = int((bb['fraction_of_limit'] <= 1.05).sum())
            w('- **ขีดจำกัด bang-bang** (ไวต่อมุมที่ "ใหญ่เกินจริง"): ถ้ารถวิ่งชนเพดานความเร็ว ±v ไป-กลับ แอมพลิจูดลดได้เร็วสุดราว (2/π)·v·ω0²/g '
              '→ สัดส่วนที่วัดได้ต้อง ≤ 1 · ได้ %s (เฉลี่ย %d รอบ ช่วง %s–%s · ≤ 1.05 จำนวน %d/%d รอบ) → ต่ำกว่า 1 ได้เพราะรถกลับทิศไม่ได้ทันที '
              '· ถ้ามุมถูกขยายเกินจริง k เท่า สัดส่วนนี้จะโตตาม k'
              % (js_fixed(bb['fraction_of_limit'].mean(), 2), len(bb), js_fixed(bb['fraction_of_limit'].min(), 2),
                 js_fixed(bb['fraction_of_limit'].max(), 2), nb, len(bb)))
            w('')
        on = phys[(phys['mode'] == 1) & (phys['test'] == 'damp') & (phys['closed_r2_exp'].notna() | phys['fraction_of_limit'].notna())]
        if len(on):
            rows = []
            for (tg, m, r_), g in on.groupby(['test_group', 'mass_g', 'rope_mm'], sort=True):
                off = frO[(frO['mass_g'] == m) & (frO['rope_mm'] == r_)] if len(frO) else frO
                z_off = off['zeta'].mean() if len(off) else NAN
                ge = g[g['closed_shape'] == 'exponential']
                z_on = ge['closed_zeta_eff'].mean() if len(ge) else NAN
                n_lin = int(g['closed_shape'].fillna('').astype(str).str.startswith('เส้นตรง').sum())
                rows.append([tg, '%s g' % js_num(m), '%s mm' % js_num(r_), len(g), '%d / %d' % (len(ge), n_lin),
                             js_fixed(g['dAdt_measured_deg_s'].mean(), 2), js_fixed(g['fraction_of_limit'].mean(), 2),
                             '%s / %s' % (js_fixed(g['closed_r2_exp'].mean(), 2), js_fixed(g['closed_r2_lin'].mean(), 2)),
                             js_fixed(g['closed_last_above_thr_s'].mean(), 2),
                             js_fixed(ge['closed_tau_s'].mean(), 2) if len(ge) else '– (ลดแบบเส้นตรง)',
                             js_fixed(z_on, 3) if fin(z_on) else '–',
                             (js_fixed(z_on / z_off, 0) + '×') if fin(z_on) and fin(z_off) and z_off > 0 else '–'])
            w('การหายแกว่งตอนเปิดระบบ (หยุดแกว่งอยู่กับที่ · บอกความเร็วที่ระบบคุมดูดการแกว่ง ไม่ใช่สมบัติของลูกตุ้ม): '
              'ถ้ารถชนเพดานความเร็ว แอมพลิจูดจะ **ลดแบบเส้นตรง** (bang-bang) ไม่ใช่ exponential → รายงานอัตราลด (°/s) เทียบขีดจำกัดแทน '
              'และ **ไม่รายงาน τ/ζ เทียบเท่า** ของรอบแบบนั้น (ค่าที่ได้ขึ้นกับมุมเริ่มและช่วงที่ฟิต):')
            w('')
            L.extend(md_table(['การทดลอง', 'มวล', 'เชือก', 'n', 'รูปการลด exp / เส้นตรง', 'อัตราลดช่วงชนเพดาน (°/s)', 'สัดส่วนของขีดจำกัด',
                               'R² exp / R² เส้นตรง', 'หยุดแกว่งที่ (เกินเกณฑ์ครั้งสุดท้าย, s)', 'τ เทียบเท่า (s)', 'ζ_eff', 'ζ_eff ON / ζ OFF'], rows))
            w('')
        if 'phys' in figs:
            w('![ฟิสิกส์](%s)' % figs['phys'])
            w('')
        w('ตารางเต็ม: `tables/physics_check.csv` (มีคาบ, ความยาวทุกแบบ, λ จากยอดคลื่น, R² ของการฟิต, สเกลมุม (kick_*), รูปการลดของ ON)')
        w('')

    # ---------------- 7
    w('## 7. ข้อมูลเก่า (legacy) แยกตามยุคเฟิร์มแวร์ + รอบที่ไม่ทราบเวอร์ชันเฟิร์มแวร์')
    w('')
    w('รอบที่ไม่ทราบเวอร์ชันเฟิร์มแวร์ (ยุค `unknown_fw` เช่น แถวที่มีแค่ใน `board/results.csv`) ก็อยู่ในหัวข้อนี้ด้วย ไม่ปนตารางหลัก')
    w('')
    w('ผลที่เก็บก่อนมีระบบบันทึกของ Code_16 (ไฟล์ CSV 27 คอลัมน์ใน `data/legacy/` รายละเอียดแต่ละไฟล์: `data/legacy/README.md`) · '
      'ความหมายคอลัมน์เหมือนตัว final ทุกไฟล์ แต่ **วิธีวัดมุม ตัวควบคุม และเกณฑ์นิ่ง (thr) เปลี่ยนไปตามยุค** '
      'จึงแสดงแยกยุค และ **ไม่เอาไปรวมกับตารางหลัก** · ใช้เล่าเป็น "ประวัติการพัฒนา" ในเล่มได้ · '
      'ตารางในหัวข้อนี้แยกตาม thr ด้วย (หน้าเว็บไม่ได้แยก) เพราะแต่ละช่วงใช้เกณฑ์นิ่งไม่เท่ากัน และเวลานิ่งขึ้นกับ thr โดยตรง')
    w('')
    if not len(legacy):
        w('_ไม่มีข้อมูลเก่าหรือรอบที่ไม่ทราบเวอร์ชันเฟิร์มแวร์_')
        w('')
    else:
        rows = []
        for era in sorted(set(legacy['era']), key=gd.era_order):
            g = legacy[legacy['era'] == era]
            rows.append([era, gd.era_label(era), len(g), int(g['valid'].sum()), '%s → %s' % ep_range(g),
                         ', '.join(sorted(set(js_num(x) for x in g['thr_deg'].dropna()))), gd.ERAS.get(era, ('', '', '?', ''))[2]])
        L.extend(md_table(['ยุค', 'เฟิร์มแวร์', 'แถว', 'valid', 'ช่วงเวลา', 'thr (°)', 'เทียบกับ final ได้ไหม'], rows))
        w('')
        for i_, (era, d) in enumerate(LS.items(), start=1):
            w('### 7.%d ยุค %s — %s' % (i_, era, gd.era_label(era)))
            w('')
            w('ข้อควรระวัง: ' + gd.ERAS.get(era, ('', '', '', '–'))[3])
            files = sorted(set(legacy.loc[legacy['era'] == era, 'legacy_file'].dropna()))
            w('')
            w('ไฟล์: ' + (', '.join('`%s`' % f for f in files) if files else '`data/board/results.csv` / `data/runs/`'))
            w('')
            ge_ = legacy[(legacy['era'] == era) & ~legacy['excluded']]
            parts_ = []
            for md_, lab_ in ((0, 'OFF'), (1, 'ON')):
                s_ = ge_[ge_['mode'] == md_]
                if len(s_):
                    nm_ = s_['end_reason_name'].fillna('other')
                    fails_ = {k_: int((nm_ == k_).sum()) for k_ in FAIL_KEYS[:-1]}
                    fails_['other'] = int((~nm_.isin(gd.END_NAMES)).sum())
                    ft_ = fail_txt(fails_)
                    parts_.append('%s %d/%d%s' % (lab_, int(s_['valid'].sum()), len(s_), (' (ไม่ครบ: %s)' % ft_) if ft_ else ''))
            if parts_:
                w('จบครบ (นิ่งแล้ว/หมดเวลา) / ทั้งหมด: ' + ' · '.join(parts_) + ' — ตารางข้างล่างใช้เฉพาะรอบที่จบครบ')
                w('')
            any_ = False
            for k in ('still', 'swung', 'damp'):
                if d[k]:
                    any_ = True
                    w('*%s*' % KINDS[k]['title'])
                    w('')
                    L.extend(web_table_md(d[k], k, by_thr=True))
                    w('')
            if not any_:
                w('_ไม่มีรอบที่ valid ในยุคนี้_')
                w('')
        if 'legacy' in figs:
            w('![legacy](%s)' % figs['legacy'])
            w('')
        w('ตารางเดียวกันเป็นตัวเลข: `tables/legacy_summary.csv` · ทุกแถวพร้อมยุค: `tables/all_runs.csv` (คอลัมน์ `era`, `legacy_file`, `legacy_row`)')
        w('')

    # ---------------- 8
    w('## 8. วิธีสร้างรายงานซ้ำ + คำอธิบายสัญลักษณ์')
    w('')
    w('```')
    w('pip install -r analysis/requirements.txt     # numpy, pandas, matplotlib เวอร์ชันที่ล็อกไว้ (ไม่ใช้ scipy)')
    w('python analysis/stats.py                     # ทดสอบตัวคำนวณสถิติ (p-value เทียบค่าอ้างอิง + coverage ของช่วงเชื่อมั่น)')
    w('python analysis/metrics.py                   # ทดสอบตัวคำนวณซ้ำจากกราฟ กับตัวจำลองเฟิร์มแวร์ 500 Hz แบบ OFF')
    w('python analysis/gantry_data.py               # สรุปว่ามีข้อมูลอะไรบ้าง')
    w('python analysis/make_report.py               # สร้าง results/ ใหม่ทั้งหมด')
    w('```')
    w('')
    w('- รันซ้ำกี่ครั้งก็ได้ไฟล์เหมือนเดิม: ไม่มีเวลาที่รันฝังในไฟล์, เรียงแถวตายตัว, ไม่มีการสุ่ม · ลายนิ้วมือข้อมูลด้านบนเปลี่ยนเมื่อไฟล์ข้อมูลเปลี่ยนเท่านั้น')
    w('- เวอร์ชันที่ใช้สร้างฉบับนี้: %s · GitHub Actions ติดตั้งเวอร์ชันที่ล็อกไว้ใน `analysis/requirements.txt` และรันชุดทดสอบตัวเองก่อนสร้างรายงานทุกครั้ง'
      % versions_line())
    w('- GitHub Actions เป็นระบบที่เจ้าของ repo ตั้งค่าได้เอง (ไม่ใช่คนกลางอิสระ) แต่เก็บ log การรันทุกครั้งไว้ให้ดูได้ · '
      'อยากรู้ว่ารายงานฉบับไหนมาจากข้อมูลชุดไหน: ดูประวัติ commit ของโฟลเดอร์ `results/` บน GitHub (แต่ละ commit มีรหัส hash)')
    w('')
    L.extend(md_table(['สัญลักษณ์', 'ความหมาย'], [
        ['OFF / ON', 'ปิด (open-loop วิ่งธรรมดา, mode 0) / เปิดระบบกันแกว่ง (closed-loop, mode 1)'],
        ['valid', 'รอบที่จบแบบ "นิ่งแล้ว" หรือ "หมดเวลา" (กฎเดียวกับตารางสรุปในหน้าเว็บ) และไม่ได้ถูกตัดใน exclusions.csv'],
        ['จบครบ / ทั้งหมด', 'รอบ valid / รอบทั้งหมดของเงื่อนไข (ไม่นับที่ตัดด้วยมือ) · ส่วนที่ขาด = อัตราความล้มเหลว (ชนขอบ/เซนเซอร์ = ระบบ ON ล้มเหลว)'],
        ['~', 'ในกลุ่มนั้นมีรอบที่หมดเวลาก่อนนิ่ง: เวลานิ่งเป็นค่าประมาณ (ฟิต exponential 2 จุดของบอร์ด) หรือไม่มีค่า — กฎเดียวกับหน้าเว็บ · ไม่คำนวณ p/CI'],
        ['–', 'คำนวณไม่ได้ (ไม่มีข้อมูล, n < 2, ค่าเฉลี่ย ≤ 0, มีค่าประมาณ ~, หารศูนย์) — ไม่เดาค่าเอง'],
        ['n ปิด/เปิด', 'จำนวนรอบ OFF / ON ในเงื่อนไขนั้น'],
        ['mean ± SD', 'ค่าเฉลี่ย ± ส่วนเบี่ยงเบนมาตรฐาน (หารด้วย n − 1) · ค่าเฉลี่ยบวกซ้าย→ขวาตามลำดับเวลาแบบเดียวกับหน้าเว็บ'],
        ['95% CI', 'ช่วงเชื่อมั่น 95% (ค่าประมาณ) · ของ OFF/ON = R·exp(±t·se) แบบ log-ratio t-interval (delta method + df แบบ Welch) · '
                   '% ลดลง = 100·(1 − 1/R) ที่ปลายช่วงเดียวกัน · จำลองแล้วครอบค่าจริง ~92–97% ที่ n = 2–8'],
        ['ลดลง %', '(ค่าเฉลี่ย OFF − ค่าเฉลี่ย ON) / ค่าเฉลี่ย OFF × 100'],
        ['OFF/ON, เร็วขึ้น', 'ค่าเฉลี่ย OFF ÷ ค่าเฉลี่ย ON (ตาราง "หยุดแกว่งที่" หารด้วย max(ON, 0.1) แบบเดียวกับหน้าเว็บ)'],
        ['Welch t, df, p', 't-test สองกลุ่มที่ไม่สมมติว่าความแปรปรวนเท่ากัน · p สองทางจาก Student-t (คำนวณเองใน stats.py)'],
        ['Hedges g', 'ขนาดผล = (OFF − ON)/SD รวม แก้ bias ตัวอย่างน้อย · ≈0.2 เล็ก, 0.5 กลาง, ≥0.8 ใหญ่'],
        ['thr, hold', 'เกณฑ์นิ่ง: แอมพลิจูด < thr องศา และรถช้ากว่า 5 mm/s ต่อเนื่อง hold วินาที (hold ไม่ได้นับรวมในเวลานิ่ง)'],
        ['เข้าจังหวะ (sync)', 'เว็บปรับความเร็ว/เวลาจอดให้เข้าจังหวะคาบแกว่ง = เคสแย่สุดของ OFF (แรงกระตุกเสริมกัน) · ตารางสถิติแยกกลุ่มถ้าปนกัน'],
        ['uid', 'รหัสประจำรอบ = epoch (วินาที UTC ที่บอร์ดบันทึกผล) + "_" + Run# · ใช้ใส่ exclusions.csv'],
        ['legacy / era', 'ข้อมูลก่อน Code_16 / ยุคเฟิร์มแวร์ที่อนุมานจากเวลาและหลักฐาน (ดู data/legacy/README.md)'],
    ]))
    w('')
    w('ความหมายของทุกคอลัมน์ (27 คอลัมน์ผล + 13 คอลัมน์กราฟ): `data/README.md`')
    w('')
    return '\n'.join(L)


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description='สร้าง results/ (REPORT.md + ตาราง + รูป) จาก data/')
    ap.add_argument('--data-dir', default=str(REPO / 'data'))
    ap.add_argument('--out', default=str(REPO / 'results'))
    ap.add_argument('--include-demo', action='store_true', help='รวมข้อมูลจำลองจากโหมด demo (ทดสอบเท่านั้น)')
    a = ap.parse_args(argv)
    try:
        ds, R, M = build(a.data_dir, a.out, a.include_demo)
    except OutputLocked as e:
        print('[!] เขียนทับไฟล์ผลลัพธ์เดิมไม่ได้ (เปิดค้างอยู่ใน Excel/โปรแกรมอื่น?) — ปิดไฟล์เหล่านี้แล้วรันใหม่ · ยังไม่ได้แตะไฟล์ไหนเลย:')
        print(e)
        return 1
    print('รายงาน: %s' % (Path(a.out) / 'REPORT.md'))
    print('รอบทั้งหมด %d · ตารางหลัก %d · legacy %d · คำเตือน %d' % (len(R), len(M), int((R['source_kind'] == 'legacy').sum()) if len(R) else 0,
                                                                 len(ds.warnings)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
