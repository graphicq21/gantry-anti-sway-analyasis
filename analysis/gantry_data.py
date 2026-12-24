# -*- coding: utf-8 -*-
"""gantry_data.py — โหลดข้อมูลการทดลองทั้งหมดใน data/ เป็นตารางเดียว (1 แถว = 1 รอบการทดลอง = 1 uid)

แหล่งข้อมูล (ลำดับความสำคัญเวลา uid ซ้ำกัน: run_json > board_csv > legacy)
  data/runs/<YYYY-MM>/<NAME>.json   ผล 1 รอบ + คำสั่งตอนเริ่ม + ค่าตั้งตอนเริ่ม (รูปแบบ gantry-run/1 จากเว็บ Code_16)
  data/runs/<YYYY-MM>/<NAME>.csv    กราฟของรอบนั้น ~50 Hz (มีเฉพาะบางรอบ) → has_trace / trace_path
  data/board/results.csv            สำเนาตารางผลในบอร์ดตอนส่งล่าสุด (เว็บสร้างจาก /api/results, 27 คอลัมน์) ใช้เฉพาะแถวที่ไม่มีไฟล์ .json
  data/legacy/*.csv                 ผลก่อนมี Code_16 (27 คอลัมน์เดียวกัน) → source_kind = legacy + ยุคเฟิร์มแวร์ (era) · เช็ก sha256 ทุกครั้ง
  data/firmware_corrections.csv     แก้ป้ายเฟิร์มแวร์ที่บันทึกมาผิด (พร้อมหลักฐาน) — ข้อมูลดิบไม่ถูกแก้
  data/exclusions.csv               uid ที่ตัดออกจากการวิเคราะห์ (พร้อมเหตุผล) — ข้อมูลดิบไม่ถูกลบ · ทนไฟล์ ANSI/หัวคอลัมน์ต่างรูป

ใช้ในโค้ด:   from gantry_data import load_all, load_trace
             ds = load_all('data');  ds.runs  (pandas DataFrame)
บรรทัดคำสั่ง: python analysis/gantry_data.py [--data-dir DIR] [--include-demo]   → พิมพ์สรุปว่ามีข้อมูลอะไรบ้าง

ตารางยุคเฟิร์มแวร์ของไฟล์ legacy ในไฟล์นี้ (LEGACY_FILES / ERAS) ต้องตรงกับ data/legacy/README.md
"""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TZ = timezone(timedelta(hours=7))          # เวลาไทย UTC+7 (ไม่มี DST) — ไม่พึ่ง tzdata
REPO = Path(__file__).resolve().parent.parent
DEFAULT_DATA = REPO / 'data'

# ------------------------------------------------------------------ รหัสต่าง ๆ (protocol.h / Bord_2_WebServer.ino)
END_NAMES = ['ok', 'timeout', 'user_stop', 'soft_limit', 'sensor', 'not_still', 'limit_switch']
END_TH = ['นิ่งแล้ว', 'หมดเวลา', 'กด STOP', 'ชนขอบ', 'เซนเซอร์', 'ไม่นิ่งก่อนเริ่ม', 'ชนลิมิตสวิตช์']
SET_NAMES = ['none', 'measured', 'estimated']
OPT_DAMP, OPT_SHUTTLE, OPT_SYNC, OPT_WAIT, OPT_SWUNG = 4, 8, 16, 32, 64
VALID_ENDS = (0, 1)                        # ใช้เทียบ OFF/ON ได้ (กฎเดียวกับตารางสรุปในหน้าเว็บ)

# 27 คอลัมน์ของ /results.csv  ↔  key ใน JSON (/api/results, result ของไฟล์ run)
RESULT_COLUMNS = [
    ('no', 'i'), ('epoch', 'ep'), ('run_id', 'run'), ('mode', 'mode'), ('mass_g', 'm'), ('rope_mm', 'r'),
    ('trial', 'tr'), ('dist_mm', 'd'), ('vmax_mms', 'v'), ('amax_mms2', 'a'), ('profile_s', 'T'),
    ('max_swing_moving_deg', 'mm'), ('max_swing_after_deg', 'ma'), ('settle_s', 'st'), ('settle_type', 'set'),
    ('total_s', 'tt'), ('thr_deg', 'th'), ('final_err_mm', 'fe'), ('overshoot_mm', 'ov'), ('max_accel_mms2', 'ac'),
    ('end_reason', 'end'), ('soft_limit', 'sl'), ('test', 'o'), ('trips', 'n'), ('swung', 'o'),
    ('start_amp_deg', 'a0'), ('still_at_s', 'sa'),
]
CSV_HEADER = [c for c, _ in RESULT_COLUMNS]
# ค่าตัวเลขที่ JSON กับ CSV ต้องตรงกัน (± ความละเอียดที่ CSV พิมพ์)
NUM_FIELDS = [  # (json key, tidy column, CSV decimals)
    ('d', 'dist_mm', 1), ('v', 'vmax_mms', 1), ('a', 'amax_mms2', 0), ('T', 'profile_s', 3),
    ('mm', 'max_swing_moving_deg', 3), ('ma', 'max_swing_after_deg', 3), ('st', 'settle_s', 3),
    ('tt', 'total_s', 3), ('th', 'thr_deg', 2), ('fe', 'final_err_mm', 2), ('ov', 'overshoot_mm', 2),
    ('ac', 'max_accel_mms2', 0), ('a0', 'start_amp_deg', 2), ('sa', 'still_at_s', 2),
]
TRACE_COLS = ['t_s', 'x_mm', 'v_mms', 'theta_deg', 'omega_dps', 'amp_deg', 'a_mms2', 'state', 'leg', 'parked',
              'to_a', 'theta_y_deg', 'amp_y_deg']
CFG_KEYS = ['spm', 'smin', 'smax', 'com', 'z1', 'wc', 'z2', 'alim', 'vlim', 'axis', 'ginv', 'dinv', 'lim', 'ppr',
            'rpm', 'emar', 'ts', 'swmax', 'auto', 'cv']

# ------------------------------------------------------------------ ยุคเฟิร์มแวร์ (ต้องตรงกับ data/legacy/README.md)
# Board1 ตัว final = Test_14 (= Code_15 = Code_16) บันทึกโค้ดเสร็จ 2026-12-21 23:11:56 (+07:00)
# แถวที่บอร์ดบันทึกก่อนเวลานี้ "เป็นเฟิร์มแวร์ final ไม่ได้แน่นอน" → ไม่เข้าตารางหลัก
FINAL_FW_SINCE = int(datetime(2026, 12, 21, 23, 11, 56, tzinfo=TZ).timestamp())

# Board1 ที่ชื่อต่างกันแต่โค้ดเหมือนกันทุกบรรทัด → นับเป็นรุ่นเดียวกันตอนจัดกลุ่ม (ป้ายดิบในไฟล์ไม่ถูกแก้)
SAME_FW = {'Test_14': 'Code_16', 'Code_15': 'Code_16', 'Code_16': 'Code_16'}


def family(fw):
    """ป้ายเฟิร์มแวร์ → ชื่อรุ่นที่ใช้จัดกลุ่ม ('' ถ้าไม่มีป้าย)"""
    if fw is None or (isinstance(fw, float) and math.isnan(fw)) or not str(fw).strip():
        return ''
    return SAME_FW.get(str(fw).strip(), str(fw).strip())


ERAS = {  # key: (ลำดับ, ชื่อที่แสดง, เทียบกับ final ได้ไหม, เหตุผลสั้น ๆ)
    'v7': (1, 'v7 (Test7_OK) · protocol 7', 'ไม่ได้',
           'มุมเป็น "มุมที่ MPU เห็น" (~50–73% ของมุมจริง) ไม่ใช่มุมจริง · L ตั้งเองผ่าน CoM (บางไฟล์ตั้งผิด) · '
           'ตัวประมาณมุม LPF+leaky และ closed-loop รุ่นเก่า · สั่งแกว่งได้ไม่เกิน 20°'),
    'v8': (2, 'v8 (Test_8) · protocol 8', 'บางส่วน',
           'มุมจริงจากสเกลที่บอร์ดวัดเอง (ไจโรแกนเดียว) แต่ตัวคุมก่อน v10 · thr 0.3–0.4 ต่ำมาก (เวลานิ่ง/หยุดแกว่งยาวเกินจริง) · '
           'มอเตอร์หลุดสเต็ปที่ ≥ 830 rpm'),
    'v9': (3, 'v9 (Test_9_เริ่มดี) · protocol 9', 'บางส่วน',
           'ไจโร 3 แกน ±1000°/s แกว่งได้ถึง 80° แต่ยังคิดแบบลูกตุ้มธรรมดา + ตัวคุมก่อน v10 → พอใช้ได้เฉพาะ 500 g'),
    'v9_or_t10': (4, 'v9 (Test_9 หรือ Test_10_แก้WiFi — ยังไม่ยืนยัน) · protocol 9', 'ไม่ได้ (100–200 g)',
                  'ตัวคุมเหมือน Test_9 · ช่วงนั้นปิดวัดเอง (แกน X อย่างเดียว) · CLAUDE.md บันทึกไว้ว่าผล 100/200 g ชุดนี้ใช้เทียบไม่ได้ '
                  '(มุม/คาบผิด ตัวชดเชยปั๊มลูกตุ้มเอง)'),
    'v10': (5, 'v10 (Test_11 ตัวแรก) · protocol 10', 'ไม่ได้ (ON) / บางส่วน (OFF)',
            'เริ่มใช้ observer + โมเดลตามก้อน แต่ closed-loop สั่นถี่ ~9 Hz จนต้องกด STOP · มีตัวกันแกว่งโตที่หยุดรอบได้ '
            '(จบแบบ "เซนเซอร์" — อ้างอิงโค้ด v10 ที่ผู้พัฒนาสำรองไว้ตอนวิเคราะห์ ไม่ได้อยู่ใน repo) · ปิดวัดเองอยู่'),
    'v10.1': (7, 'v10.1 (Test_11 ตัวแก้) · protocol 10', 'บางส่วน',
              'ตัวคุมตระกูลเดียวกับ final (∫θ ผสม + obsLpf) แต่ยังไม่มี S-curve · แถว 1–42 ของไฟล์ปิดวัดเอง ใช้ CoM ตัวเดียวทุกก้อน '
              '(ก้อน 100/500 g ใช้คาบผิด) · แถวที่ใช้ได้ดีสุด = 15–20 และ 43–46'),
    'v11': (8, 'v11 (Test_12_หักล้างให้สมูท) · protocol 11', 'บางส่วน',
            'มี 2 วิธีหักล้าง (นุ่ม = ค่าเริ่มต้น / เร็ว) แต่ผลไม่ได้บันทึกว่าใช้แบบไหน (เดาจาก max_accel: 800 = เร็ว, ~350–380 = นุ่ม) · '
            'open-loop เหมือน final'),
    'final': (20, 'ข้อมูลหลัก: บันทึกผ่านเว็บ Code_16 ขึ้นไป พร้อมป้ายเฟิร์มแวร์ตอนเริ่มรอบ (Test_14, Code_17 · protocol 12)',
              'ใช่ (ข้อมูลหลัก)', 'ข้อมูลหลักของรายงาน'),
    'unknown_fw': (10, 'ไม่ทราบเวอร์ชันเฟิร์มแวร์ (ไม่มีป้ายที่บันทึกตอนเริ่มรอบ)', 'ไม่รู้',
                   'แถวที่ไม่มีป้ายเฟิร์มแวร์ตอนเริ่มรอบ (มาจาก board/results.csv อย่างเดียว, ไฟล์รอบที่ firmware_source = none, '
                   'ผลที่บอร์ดยังไม่มีนาฬิกา, หรือป้ายขัดกับเวลา) → รายงานแยกแบบเดียวกับข้อมูลเก่า ไม่ปนตารางหลัก'),
    'legacy_unknown': (12, 'ไฟล์ legacy ที่ไม่รู้ยุค (ไม่มีในตารางยุค หรือไฟล์ถูกแก้ sha256 ไม่ตรง)', 'ไม่รู้',
                       'เพิ่มไฟล์ลงตาราง LEGACY_FILES + data/legacy/README.md (ไฟล์ใหม่) หรือคืนไฟล์ต้นฉบับจากประวัติ git (ไฟล์ถูกแก้)'),
}
LEGACY_ERAS = ['v7', 'v8', 'v9', 'v9_or_t10', 'v10', 'v10.1', 'v11', 'legacy_unknown']
SIDE_ERAS = LEGACY_ERAS + ['unknown_fw']           # ทุกยุคที่ไม่เข้าตารางหลัก → รายงานแยกหัวข้อ 7

LEGACY_FILES = {  # ชื่อไฟล์ใน data/legacy/ → ที่มา + ยุคของแต่ละช่วงแถว (เลขแถว = ลำดับแถวข้อมูลในไฟล์ เริ่ม 1)
    'legacy_2026-12-11_2231_v7_gantry_results_1_root.csv': dict(
        orig='Code โปรเจคเครนกันแกว่ง\\gantry_results (1).csv',
        sha256='9f87c0a4cca7fe3b7483acd0d0893d1d09e47890c25ddd664642fb48c8f45916',
        segments=[(1, None, 'v7', 'คืนแรกหลังอัป v7 · thr 1.0 (แถว 1–2) → 0.8')]),
    'legacy_2026-12-11_2247_v7_500g_25cm.csv': dict(
        orig='Code โปรเจคเครนกันแกว่ง\\500g_25cm.csv',
        sha256='94994b54d9966ae7162ead205a224f47506b3f469e2ca225cbc864d6d0750f9c',
        segments=[(1, None, 'v7', 'ชื่อไฟล์บอก 25 cm แต่ทุกแถวป้ายเชือก 200 mm · thr 0.7')],
        label_caveat='ป้ายเชือก 20 cm มาจากไฟล์ 500g_25cm.csv (ชื่อไฟล์บอก 25 cm — เชือกจริงน่าจะ 25 cm)'),
    'legacy_2026-12-14_2026_v7_Test_7.csv': dict(
        orig='Code โปรเจคเครนกันแกว่ง\\Test_7.csv',
        sha256='d3c690edded9510858a3a1909a91d055d451015d2b61341c2283f1483bf97f85',
        segments=[(1, None, 'v7', 'L ในบอร์ด 325 mm แต่ของจริง ~258 mm · มีแต่ ON · thr 0.4')]),
    'legacy_2026-12-15_1619_v8_gantry_results.csv': dict(
        orig='Downloads\\gantry_results.csv',
        sha256='528829f3f050a86f068bb6d1fcdfa938a6746980fe757ce956877f1daa54a9fc',
        segments=[(1, None, 'v8', 'thr 0.4 (แถว 1–5) → 0.3 · ชนลิมิต 4 แถว = มอเตอร์หลุดสเต็ป')]),
    'legacy_2026-12-15_1820_v9_gantry_results_1.csv': dict(
        orig='Downloads\\gantry_results (1).csv',
        sha256='cace8e5cc425a8ce5fc6374f97410ae39eca0a37fde6abe1927ab42bef51d6d0',
        segments=[(1, None, 'v9', 'แกว่งใหญ่ ~50° (ช่วงไม่เชิงเส้น) · ไม่รู้ว่าเปิดวัดเองไหม')]),
    'legacy_2026-12-15_2220_v9_gantry_results_2.csv': dict(
        orig='Downloads\\gantry_results (2).csv',
        sha256='3163eb41f35f426ac76495e7c88796098c390844eb71dfa8a46dcd1a286c4597',
        segments=[(1, 9, 'v9', 'Test_9 แน่นอน · thr 2.0 ใน 3 แถวแรก'),
                  (10, None, 'v9_or_t10', 'Test_9 หรือ Test_10 (ยังไม่ยืนยัน)')]),
    'legacy_2026-12-17_2038_v10_Test11.csv': dict(
        orig='Code โปรเจคเครนกันแกว่ง\\Test11.csv',
        sha256='fe77bb68a2f75fb2ebf69788389526e26023d039d64362c4e976367ab99dbcb9',
        segments=[(1, 8, 'v10', 'v10 (แถว 1–6 ตรงกับสถานะบอร์ดที่อ่านไว้ตอน 20:50 — บันทึกการพัฒนา ไม่ได้เก็บไว้ใน repo) · '
                              'closed-loop สั่นถี่ ~9 Hz จบด้วยกด STOP/เซนเซอร์ (แถว 5 น่าจะเป็นตัวกันแกว่งโต · แถว 4 แยกสาเหตุไม่ได้)'),
                  (9, 14, 'v10', 'v10 (อนุมานจากเวลา ความมั่นใจสูง: v10.1 คอมไพล์ครั้งแรก 21:14) · ปิดวัดเอง'),
                  (15, 20, 'v10.1', 'v10.1 · ปิดวัดเอง · แถว 15–20 = รอบที่จูนกับรางจริง (ใช้ได้ดีสุดชุดหนึ่ง)'),
                  (21, 42, 'v10.1', 'v10.1 (อาจมีตัวแก้เกณฑ์ 20% แล้ว — ยังไม่ยืนยัน) · ปิดวัดเอง ใช้ CoM ตัวเดียวทุกก้อน'),
                  (43, None, 'v10.1', 'v10.1 · เปิดวัดเอง (auto-ID ON) แล้ว (ใช้ได้ดีสุดชุดหนึ่ง)')]),
    'legacy_2026-12-21_2112_v11_gantry_results_3.csv': dict(
        orig='Downloads\\gantry_results (3).csv',
        sha256='d1f9fd8feb52588c0e195a3afaa29266de94f218f83f2701d742be06c91e7419',
        segments=[(1, None, 'v11', 'ไม่ได้บันทึกว่าหักล้างแบบนุ่มหรือเร็ว (เดาจาก max_accel)')]),
}

# ชื่อไฟล์รอบ (Code_16): YYYYMMDD-HHMMSS_<test>_<ON|OFF>_m<mass>_L<rope>_run<id>[_i<index>]
RUN_NAME_RE = re.compile(r'^(\d{8}-\d{6}|nodate)_(shuttle|damp|move)_(ON|OFF)_m(\d+(?:\.\d+)?)_L(\d+(?:\.\d+)?)_run(\d+)(?:_i(\d+))?$')


# ------------------------------------------------------------------ helpers
def num(v):
    """แปลงเป็น float (ไม่ได้ = NaN) รับ '', None, 'nan', ตัวเลขในรูปข้อความ."""
    if v is None:
        return math.nan
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        f = float(v)
        return f if math.isfinite(f) else math.nan
    s = str(v).strip()
    if s == '':
        return math.nan
    try:
        f = float(s)
    except ValueError:
        return math.nan
    return f if math.isfinite(f) else math.nan


def as_int(v):
    f = num(v)
    return int(round(f)) if math.isfinite(f) else None


def local_iso(ep):
    if not ep or not math.isfinite(ep) or ep <= 0:
        return ''
    return datetime.fromtimestamp(int(ep), TZ).strftime('%Y-%m-%dT%H:%M:%S+07:00')


def local_txt(ep):
    if not ep or not math.isfinite(ep) or ep <= 0:
        return '–'
    return datetime.fromtimestamp(int(ep), TZ).strftime('%d/%m/%Y %H:%M')


def uid_of(ep, run, i=None, where=None):
    """uid ตามสัญญาข้อมูล: '<ep>_<run>'
    ถ้าบอร์ดยังไม่มีนาฬิกา (ep = 0) ไม่มีรหัสที่คงที่ข้ามการส่งออก: แถวจาก board CSV = '0_<run>_board<no>' (ใช้ได้แค่ในไฟล์นั้น),
    legacy = '0_<run>_<ไฟล์>_r<แถว>', JSON (ไม่ควรมี) = '0_<run>_i<index>'"""
    ep = as_int(ep) or 0
    run = as_int(run)
    if ep:
        return '%d_%s' % (ep, run)
    if where:
        return '0_%s_%s' % (run, where)
    return '0_%s_i%s' % (run, as_int(i) if as_int(i) is not None else 'x')


def test_of_opts(o):
    o = as_int(o) or 0
    return 'damp' if o & OPT_DAMP else ('shuttle' if o & OPT_SHUTTLE else 'move')


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def rel(p, base):
    try:
        return Path(p).resolve().relative_to(Path(base).resolve()).as_posix()
    except ValueError:
        return Path(p).as_posix()


def era_label(key):
    return ERAS.get(key, (99, key, '', ''))[1]


def era_order(key):
    return ERAS.get(key, (99, key, '', ''))[0]


def legacy_era_of(fname, row):
    meta = LEGACY_FILES.get(fname)
    if not meta:
        return 'legacy_unknown', 'ไฟล์นี้ไม่มีในตาราง LEGACY_FILES'
    for a, b, era, note in meta['segments']:
        if row >= a and (b is None or row <= b):
            return era, note
    return 'legacy_unknown', 'แถวนี้ไม่อยู่ในช่วงที่กำหนดไว้'


# ------------------------------------------------------------------ dataset
class Dataset:
    """ผลการโหลด: runs (DataFrame 1 แถว/uid) + คำเตือน + รายการไฟล์ (manifest) + ข้อมูลประกอบ"""

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.runs = pd.DataFrame()
        self.warnings = []          # ข้อความภาษาไทย (ซ้ำไม่ได้ เรียงตามลำดับที่เจอ)
        self.orphans = []           # ไฟล์กราฟที่ไม่มีผลคู่กัน
        self.manifest = []          # (path, bytes, sha256) ของไฟล์ข้อมูลทุกไฟล์
        self.exclusions = []        # (uid, reason, excluded_by, date, matched)
        self.fw_fixes = []          # (uid, ป้ายเดิม, ป้ายที่ถูก, reason, corrected_by, date, matched) จาก firmware_corrections.csv
        self.counts = {}            # จำนวนไฟล์/แถวที่อ่านจากแต่ละแหล่ง
        self.demo_dropped = 0          # จำนวนรอบ (uid ไม่ซ้ำ) จากโหมดจำลองที่ข้ามไป
        self.demo_files = 0            # จำนวนไฟล์/แถวจากโหมดจำลองที่ข้ามไป
        self.exclusions_problem = ''   # ถ้าอ่าน exclusions.csv ไม่ได้/ได้ไม่ครบ → ข้อความเตือน (รายงานโชว์ในหัวข้อ 0)
        self.legacy_hash_bad = []      # ไฟล์ legacy ที่ sha256 ไม่ตรงกับตารางยุค (ถูกแก้/บันทึกใหม่)
        self.include_demo = False
        self.board_csv_present = False
        self.config_snapshot = None

    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)


def _read_csv_rows(path, ds):
    """อ่าน CSV 27 คอลัมน์ (BOM/ไม่มี BOM, CRLF/LF) → list of dict; แถวเสียข้ามพร้อมเตือน"""
    try:
        text = Path(path).read_bytes().decode('utf-8-sig')
    except UnicodeDecodeError:
        ds.warn('อ่านไฟล์ %s ไม่ได้ (ไม่ใช่ UTF-8) — ข้ามทั้งไฟล์' % rel(path, ds.data_dir.parent))
        return []
    try:
        rows = list(csv.reader(io.StringIO(text, newline='')))
    except csv.Error as e:
        ds.warn('อ่านไฟล์ %s ไม่ได้ (รูปแบบ CSV เสีย: %s) — ข้ามทั้งไฟล์' % (rel(path, ds.data_dir.parent), e))
        return []
    if not rows:
        return []
    head = [h.strip() for h in rows[0]]
    if head[:3] != CSV_HEADER[:3] or not set(CSV_HEADER[:20]).issubset(head):
        ds.warn('ไฟล์ %s หัวตารางไม่ใช่รูปแบบผลจากบอร์ด (27 คอลัมน์) — ข้ามทั้งไฟล์' % rel(path, ds.data_dir.parent))
        return []
    out = []
    for k, r in enumerate(rows[1:], start=1):
        if not r or all(not c.strip() for c in r):
            continue
        if len(r) != len(head):
            ds.warn('ไฟล์ %s แถวข้อมูลที่ %d มี %d ช่อง (ควรเป็น %d) — ข้ามแถวนี้' % (rel(path, ds.data_dir.parent), k, len(r), len(head)))
            continue
        d = {h: c.strip() for h, c in zip(head, r)}
        if not math.isfinite(num(d.get('epoch'))) or not math.isfinite(num(d.get('run_id'))):
            ds.warn('ไฟล์ %s แถวข้อมูลที่ %d ไม่มี epoch/run_id ที่อ่านได้ — ข้ามแถวนี้' % (rel(path, ds.data_dir.parent), k))
            continue
        d['_row'] = k
        out.append(d)
    return out


def _result_from_csv(d):
    """แถว CSV → dict แบบ key JSON (o สร้างคืนจาก test + swung: บิต SYNC/WAIT หายไปใน CSV)"""
    mode_t = d.get('mode', '').strip().lower()
    mode = 1 if mode_t in ('closed', '1') else (0 if mode_t in ('open', '0') else None)
    set_t = d.get('settle_type', '').strip().lower()
    setc = SET_NAMES.index(set_t) if set_t in SET_NAMES else as_int(set_t)
    end_t = d.get('end_reason', '').strip().lower()
    endc = END_NAMES.index(end_t) if end_t in END_NAMES else as_int(end_t)
    test = d.get('test', '').strip().lower()
    o = OPT_DAMP if test == 'damp' else (OPT_SHUTTLE if test == 'shuttle' else 0)
    if as_int(d.get('swung')) == 1:
        o |= OPT_SWUNG
    r = dict(i=(as_int(d.get('no')) - 1) if as_int(d.get('no')) is not None else None, ep=num(d.get('epoch')),
             run=num(d.get('run_id')), mode=mode, set=setc, end=endc, sl=num(d.get('soft_limit')),
             m=num(d.get('mass_g')), r=num(d.get('rope_mm')), tr=num(d.get('trial')), n=num(d.get('trips')), o=o)
    for k, col, _ in NUM_FIELDS:
        r[k] = num(d.get(col))
    r['_test_txt'] = test
    r['_end_txt'] = end_t
    return r


def _base_record(res, source_kind, where=None):
    """dict ผลแบบ key JSON → แถวของตาราง tidy (ยังไม่ใส่ era/trace/config)"""
    o = as_int(res.get('o'))
    ep = num(res.get('ep'))
    ep = ep if math.isfinite(ep) else 0.0
    mode = as_int(res.get('mode'))
    setc = as_int(res.get('set'))
    endc = as_int(res.get('end'))
    test = test_of_opts(o) if o is not None else 'move'
    if res.get('_test_txt') in ('damp', 'shuttle', 'move'):
        test = res['_test_txt']
    swung = bool(o is not None and o & OPT_SWUNG)
    rec = dict(
        uid=uid_of(ep, res.get('run'), res.get('i'), where), source_kind=source_kind, sources=source_kind,
        epoch=int(ep), time_local=local_iso(ep), run_id=as_int(res.get('run')),
        row_no=(as_int(res.get('i')) + 1) if as_int(res.get('i')) is not None else None,
        mode=mode, anti_sway={0: 'OFF', 1: 'ON'}.get(mode, '?'), test=test,
        test_group=('damp' if test == 'damp' else ('shuttle_swung' if swung else 'shuttle_still') if test == 'shuttle' else 'move'),
        swung=swung, sync=None, wait=None, opts=o if source_kind == 'run_json' else None,
        mass_g=num(res.get('m')), rope_mm=num(res.get('r')), trips=num(res.get('n')), trial=num(res.get('tr')),
        settle_type=setc, settle_type_name=SET_NAMES[setc] if setc is not None and 0 <= setc < 3 else str(setc),
        end_reason=endc,
        end_reason_name=END_NAMES[endc] if endc is not None and 0 <= endc < len(END_NAMES) else (res.get('_end_txt') or str(endc)),
        soft_limit=num(res.get('sl')),
    )
    for k, col, _ in NUM_FIELDS:
        rec[col] = num(res.get(k))
    if source_kind == 'run_json' and o is not None:
        rec['sync'] = bool(o & OPT_SYNC)
        rec['wait'] = bool(o & OPT_WAIT)
    return rec


def _num_mismatch(a, b, key):
    """เทียบค่าระหว่าง JSON กับ CSV (หรือ legacy) → list ชื่อช่องที่ต่างเกินความละเอียดที่ CSV พิมพ์"""
    bad = []
    for k in ('run_id', 'mode', 'settle_type', 'end_reason', 'mass_g', 'rope_mm', 'trips', 'test', 'swung'):
        va, vb = a.get(k), b.get(k)
        if isinstance(va, float) or isinstance(vb, float):
            if not (num(va) == num(vb) or (math.isnan(num(va)) and math.isnan(num(vb)))):
                bad.append(k)
        elif va != vb:
            bad.append(k)
    for _, col, dec in NUM_FIELDS:
        va, vb = num(a.get(col)), num(b.get(col))
        if math.isnan(va) and math.isnan(vb):
            continue
        if math.isnan(va) != math.isnan(vb) or abs(va - vb) > 0.5 * 10 ** (-dec) + 1e-6 + 1e-9 * abs(va):
            bad.append(col)
    return bad


def _config_fields(cfg, mass, rope):
    out = {}
    if not isinstance(cfg, dict):
        return out
    for k in CFG_KEYS:
        if k in cfg:
            out['cfg_' + k] = num(cfg.get(k))
    for row in cfg.get('cal') or []:
        try:
            if len(row) >= 5 and num(row[0]) == mass and num(row[1]) == rope:
                out.update(cal_Lf_mm=num(row[2]), cal_len_mm=num(row[3]), cal_see_pct=num(row[4]))
        except TypeError:
            continue
    return out


def _command_fields(cmd):
    out = {}
    if not isinstance(cmd, dict):
        return out
    for src, dst in (('hold', 'hold_s'), ('tout', 'timeout_s'), ('dwell', 'cmd_dwell_s'), ('vmax', 'cmd_vmax_mms'),
                     ('amax', 'cmd_amax_mms2'), ('thr', 'cmd_thr_deg'), ('trips', 'cmd_trips'), ('tgt', 'cmd_tgt_mm')):
        if src in cmd:
            out[dst] = num(cmd.get(src))
    ends = cmd.get('ends')
    if isinstance(ends, (list, tuple)) and len(ends) == 2:
        out['end_A_mm'], out['end_B_mm'] = num(ends[0]), num(ends[1])
    if 'damp' in cmd:
        out['cmd_damp'] = num(cmd.get('damp'))
    return out


UID_RE = re.compile(r'^\d+_\d+(?:_\S+)?$')


def _read_exclusions(xp, ds):
    """data/exclusions.csv → {uid: (reason, excluded_by, date)} · ทนไฟล์ที่บันทึกจาก Excel/Notepad แบบ ANSI (Windows-874),
    หัวคอลัมน์ตัวพิมพ์ใหญ่/มีช่องว่าง, ไม่มีหัวตาราง · uid ซ้ำ = ใช้เหตุผลบรรทัดแรก (สัญญาข้อมูลข้อ 8) · บรรทัดที่ขึ้นต้น # = หมายเหตุ"""
    where = 'data/exclusions.csv'
    raw = xp.read_bytes()
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = raw.decode('cp874')
            ds.warn('%s ไม่ได้บันทึกเป็น UTF-8 (น่าจะเป็น "CSV (Comma delimited)" ของ Excel/ANSI ของ Notepad) — อ่านแบบ Windows-874 แทน '
                    '· ควรบันทึกใหม่เป็น "CSV UTF-8"' % where)
        except UnicodeDecodeError:
            text = raw.decode('utf-8', errors='replace')
            ds.warn('%s มีอักขระที่อ่านไม่ได้ — อ่าน uid ได้ แต่เหตุผลบางตัวอาจเพี้ยน · ควรบันทึกใหม่เป็น "CSV UTF-8"' % where)
    text = text.lstrip('\ufeff')
    try:
        rows = [r for r in csv.reader(io.StringIO(text, newline='')) if r and any(c.strip() for c in r)]
    except csv.Error as e:
        ds.exclusions_problem = 'อ่าน %s ไม่ได้ (รูปแบบ CSV เสีย: %s) — ไม่ได้ตัดรอบไหนออกเลย' % (where, e)
        ds.warn(ds.exclusions_problem)
        return {}
    if not rows:
        return {}
    head = [c.strip().lstrip('\ufeff').strip().lower() for c in rows[0]]
    if 'uid' in head:
        col = {k: head.index(k) for k in ('uid', 'reason', 'excluded_by', 'date') if k in head}
        data = rows[1:]
    elif UID_RE.match(rows[0][0].strip()):
        col = {'uid': 0, 'reason': 1, 'excluded_by': 2, 'date': 3}
        data = rows
        ds.warn('%s ไม่มีหัวตาราง (uid,reason,excluded_by,date) — ถือว่าคอลัมน์แรกคือ uid' % where)
    else:
        ds.exclusions_problem = ('%s ไม่มีคอลัมน์ uid (หัวตาราง: %s) — ไม่ได้ตัดรอบไหนออกเลย · หัวตารางต้องเป็น uid,reason,excluded_by,date'
                                 % (where, ','.join(rows[0])))
        ds.warn(ds.exclusions_problem)
        return {}
    ex = {}
    for r in data:
        def cell(k):
            i = col.get(k)
            return r[i].strip() if i is not None and i < len(r) else ''
        u = cell('uid')
        if not u or u.startswith('#'):
            continue
        if not UID_RE.match(u):
            ds.warn('%s มีบรรทัดที่ uid "%s" ไม่ใช่รูปแบบ <epoch>_<run> — ข้ามบรรทัดนี้' % (where, u))
            continue
        if u in ex:                                     # uid ซ้ำ: ใช้เหตุผลแรก (สัญญาข้อมูลข้อ 8)
            continue
        ex[u] = (cell('reason'), cell('excluded_by'), cell('date'))
    return ex


def _read_fw_fixes(xp, ds):
    """data/firmware_corrections.csv → {uid: (firmware_b1, reason, corrected_by, date)}
    ใช้เมื่อป้ายเฟิร์มแวร์ที่บันทึกตอนเริ่มรอบผิด (พิมพ์ผิด/หน้าเว็บจำชื่อเก่า) — ไฟล์รอบใน runs/ ไม่ถูกแก้ แก้ป้ายตอนโหลดแทน"""
    where = 'data/firmware_corrections.csv'
    try:
        rows = list(csv.DictReader(io.StringIO(xp.read_bytes().decode('utf-8-sig'), newline='')))
    except (UnicodeDecodeError, csv.Error) as e:
        ds.warn('อ่าน %s ไม่ได้ (%s) — ไม่ได้แก้ป้ายเฟิร์มแวร์รอบไหนเลย' % (where, e))
        return {}
    fx = {}
    for r in rows:
        r = {str(k or '').strip().lower(): (v or '').strip() if isinstance(v, str) or v is None else '' for k, v in r.items()}
        u, fw = r.get('uid', ''), r.get('firmware_b1', '')
        if not u or u.startswith('#'):
            continue
        if not UID_RE.match(u) or not fw:
            ds.warn('%s มีบรรทัดที่ใช้ไม่ได้ (uid "%s", firmware_b1 "%s") — ข้ามบรรทัดนี้' % (where, u, fw))
            continue
        fx.setdefault(u, (fw, r.get('reason', ''), r.get('corrected_by', ''), r.get('date', '')))
    return fx


def load_all(data_dir=None, include_demo=False):
    """โหลดทุกแหล่งใน data_dir → Dataset (ไม่มีข้อมูลเลยก็ได้ ตารางว่าง)"""
    data_dir = Path(data_dir) if data_dir else DEFAULT_DATA
    ds = Dataset(data_dir)
    ds.include_demo = include_demo
    base = data_dir.parent
    recs = {}            # uid → record
    order = []
    demo_uids = set()
    if not data_dir.exists():
        ds.warn('ไม่เจอโฟลเดอร์ข้อมูล "%s"' % data_dir.name)
        ds.runs = _to_frame([])
        return ds

    # ---- manifest: ทุกไฟล์ข้อมูล (csv/json) เรียงตาม path → ใช้ทำลายนิ้วมือของชุดข้อมูล
    for p in sorted(data_dir.rglob('*'), key=lambda q: q.relative_to(data_dir).as_posix()):
        if p.is_file() and p.suffix.lower() in ('.csv', '.json'):
            ds.manifest.append((rel(p, base), p.stat().st_size, sha256_file(p)))
    demo_marker = any((d / 'DEMO_DATA_DO_NOT_USE.txt').exists() for d in (data_dir, data_dir.parent))

    # ---- 1) run JSON
    runs_dir = data_dir / 'runs'
    json_files = sorted(runs_dir.rglob('*.json'), key=lambda q: q.relative_to(runs_dir).as_posix()) if runs_dir.exists() else []
    n_json = 0
    for p in json_files:
        try:
            j = json.loads(p.read_bytes().decode('utf-8-sig'))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            ds.warn('อ่าน %s ไม่ได้ (%s) — ข้ามไฟล์นี้' % (rel(p, base), type(e).__name__))
            continue
        if not isinstance(j, dict) or not isinstance(j.get('result'), dict):
            ds.warn('%s ไม่มีส่วน result — ข้ามไฟล์นี้' % rel(p, base))
            continue
        if j.get('format') != 'gantry-run/1':
            ds.warn('%s format = %r (ควรเป็น gantry-run/1) — อ่านต่อแบบพยายาม' % (rel(p, base), j.get('format')))
        res = j['result']
        rec = _base_record(res, 'run_json')
        if j.get('uid') and j['uid'] != rec['uid']:
            ds.warn('%s uid ในไฟล์ (%s) ไม่ตรงกับที่คำนวณจาก result (%s) — ใช้ค่าที่คำนวณ' % (rel(p, base), j['uid'], rec['uid']))
        demo = bool(j.get('demo'))
        if demo and not include_demo:
            ds.demo_files += 1
            demo_uids.add(rec['uid'])
            continue
        n_json += 1
        src = j.get('source') or {}
        cmd, cfg = j.get('command'), j.get('config')
        fw = src.get('firmware_b1')
        fw = str(fw).strip() if fw is not None and str(fw).strip() else None
        rec.update(demo=demo, json_path=rel(p, base), firmware_b1=fw, firmware_source=src.get('firmware_source'),
                   web_build=src.get('web_build') or None, protocol=num(src.get('protocol')),
                   exporter=src.get('exporter') or None, config_source=j.get('config_source') or ('run_start' if cfg else 'none'))
        if rec['epoch'] <= 0:
            ds.warn('%s มี epoch = 0 (สัญญาข้อมูลบอกว่าไม่ควรมีไฟล์รอบแบบนี้) — ใช้ได้แต่ไม่เข้าตารางหลัก' % rel(p, base))
        rec.update(_command_fields(cmd))
        rec.update(_config_fields(cfg, rec['mass_g'], rec['rope_mm']))
        tr = j.get('trace') if isinstance(j.get('trace'), dict) else None
        tp = p.with_suffix('.csv')
        if tp.exists():
            rec.update(has_trace=True, trace_path=rel(tp, base))
            if tr is None:
                rec['trace_note'] = 'มีไฟล์กราฟแม้ json.trace = null'
            if tr and num(tr.get('rows')) == num(tr.get('rows')):
                rec['trace_rows_json'] = num(tr.get('rows'))
                rec['trace_duration_json'] = num(tr.get('duration_s'))
                rec['trace_t0_wall_epoch'] = num(tr.get('t0_wall_epoch'))
        elif tr:
            ds.warn('%s บอกว่ามีกราฟ (%s) แต่ไม่เจอไฟล์ .csv' % (rel(p, base), tr.get('file')))
        if rec['uid'] in recs:
            ds.warn('uid %s มีไฟล์ JSON ซ้ำ: %s กับ %s — ใช้ไฟล์แรก' % (rec['uid'], recs[rec['uid']]['json_path'], rec['json_path']))
            continue
        recs[rec['uid']] = rec
        order.append(rec['uid'])
    ds.counts['run_json'] = n_json

    # ---- 2) board/results.csv (เฉพาะแถวที่ไม่มี JSON)
    bp = data_dir / 'board' / 'results.csv'
    n_board = n_board_new = 0
    if bp.exists():
        ds.board_csv_present = True
        for d in _read_csv_rows(bp, ds):
            n_board += 1
            res = _result_from_csv(d)
            rec = _base_record(res, 'board_csv', 'board%s' % (as_int(d.get('no')) if as_int(d.get('no')) is not None else d['_row']))
            if rec['uid'] in demo_uids or (demo_marker and not include_demo):
                ds.demo_files += 1
                demo_uids.add(rec['uid'])
                continue
            if rec['uid'] in recs:
                old = recs[rec['uid']]
                old['sources'] += '+board_csv'
                bad = _num_mismatch(old, rec, rec['uid'])
                if bad:
                    ds.warn('uid %s: ค่าใน JSON กับ board/results.csv ไม่ตรงกัน (%s)' % (rec['uid'], ', '.join(bad)))
                continue
            rec.update(demo=bool(demo_marker), config_source='none', board_row=d['_row'])
            recs[rec['uid']] = rec
            order.append(rec['uid'])
            n_board_new += 1
    ds.counts['board_csv_rows'] = n_board
    ds.counts['board_csv_only'] = n_board_new
    ds.demo_dropped = len(demo_uids)
    cp = data_dir / 'board' / 'config.json'
    if cp.exists():
        try:
            ds.config_snapshot = json.loads(cp.read_bytes().decode('utf-8-sig'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            ds.warn('อ่าน data/board/config.json ไม่ได้')

    # ---- 3) legacy
    leg_dir = data_dir / 'legacy'
    leg_uid = {}
    n_leg = 0
    man_sha = {m[0]: m[2] for m in ds.manifest}
    for p in (sorted(leg_dir.glob('*.csv'), key=lambda q: q.name) if leg_dir.exists() else []):
        hash_ok = True
        if p.name not in LEGACY_FILES:
            ds.warn('ไฟล์ legacy %s ไม่มีในตารางยุค (LEGACY_FILES) — นับเป็นยุค "ไม่รู้"' % p.name)
        else:
            sha = man_sha.get(rel(p, base)) or sha256_file(p)
            if sha != LEGACY_FILES[p.name]['sha256']:
                hash_ok = False
                ds.legacy_hash_bad.append(p.name)
                ds.warn('ไฟล์ legacy %s ถูกแก้/บันทึกใหม่ (sha256 ไม่ตรงกับตารางยุค) — ยุคที่กำหนดตามเลขแถวเชื่อไม่ได้แล้ว '
                        '→ ทุกแถวของไฟล์นี้เป็นยุค "ไม่รู้" (legacy_unknown) · ถ้าตั้งใจแก้ ให้อัปเดต LEGACY_FILES + data/legacy/README.md' % p.name)
        for d in _read_csv_rows(p, ds):
            n_leg += 1
            res = _result_from_csv(d)
            rec = _base_record(res, 'legacy', '%s_r%d' % (p.stem, d['_row']))
            era, note = legacy_era_of(p.name, d['_row']) if hash_ok else ('legacy_unknown', 'ไฟล์ถูกแก้ (sha256 ไม่ตรง) — ไม่รู้ยุค')
            rec.update(era=era, era_note=note, legacy_file=p.name, legacy_row=d['_row'], demo=False, config_source='none')
            if rec['uid'] in leg_uid:
                ds.warn('legacy uid %s ซ้ำ (%s แถว %d กับ %s) — ใช้แถวแรก' % (rec['uid'], p.name, d['_row'], leg_uid[rec['uid']]))
                continue
            leg_uid[rec['uid']] = '%s แถว %d' % (p.name, d['_row'])
            if rec['uid'] in recs:
                old = recs[rec['uid']]
                old['sources'] += '+legacy'
                old['legacy_file'], old['legacy_row'] = p.name, d['_row']
                old['era'], old['era_note'] = era, 'แถวเดียวกับไฟล์ legacy %s แถว %d · %s' % (p.name, d['_row'], note)
                bad = _num_mismatch(old, rec, rec['uid'])
                if bad:
                    ds.warn('uid %s: ค่าใน %s กับ legacy %s ไม่ตรงกัน (%s)' % (rec['uid'], old['source_kind'], p.name, ', '.join(bad)))
                continue
            recs[rec['uid']] = rec
            order.append(rec['uid'])
    ds.counts['legacy_rows'] = n_leg

    # ---- 4) กราฟที่ไม่มี JSON คู่กัน: จับคู่กับแถว board_csv/legacy ด้วย uid ที่ถอดจากชื่อไฟล์
    if runs_dir.exists():
        for p in sorted(runs_dir.rglob('*.csv'), key=lambda q: q.relative_to(runs_dir).as_posix()):
            if p.with_suffix('.json').exists():
                continue
            m = RUN_NAME_RE.match(p.stem)
            uid = None
            if m and m.group(1) != 'nodate':
                ep = int(datetime.strptime(m.group(1), '%Y%m%d-%H%M%S').replace(tzinfo=TZ).timestamp())
                uid = '%d_%s' % (ep, m.group(6))
            elif m and m.group(7) is not None:
                uid = '0_%s_i%s' % (m.group(6), m.group(7))
            r = recs.get(uid) if uid else None
            if r is not None and not r.get('has_trace'):
                r.update(has_trace=True, trace_path=rel(p, base), trace_note='กราฟไม่มี JSON คู่ → จับคู่ด้วยชื่อไฟล์')
            else:
                ds.orphans.append(rel(p, base))
                ds.warn('ไฟล์กราฟ %s ไม่มีผลคู่กัน (ไม่มี .json และไม่เจอแถวผลที่ uid ตรงกัน) — ไม่ได้ใช้' % rel(p, base))

    # ---- 4.5) แก้ป้ายเฟิร์มแวร์ที่บันทึกมาผิด (ก่อนตัดสินยุค) — เฉพาะรอบที่มีป้ายอยู่แล้ว ไม่ใช้เติมป้ายให้รอบที่ไม่มี
    fp = data_dir / 'firmware_corrections.csv'
    for u, (fw, reason, who, date) in (_read_fw_fixes(fp, ds) if fp.exists() else {}).items():
        old = recs[u].get('firmware_b1') if u in recs else None
        ok = bool(old) and recs[u].get('source_kind') == 'run_json'
        ds.fw_fixes.append((u, old or '', fw, reason, who, date, ok))
        if ok:
            recs[u]['firmware_b1'] = fw
        else:
            ds.warn('data/firmware_corrections.csv: uid %s %s — ไม่ได้แก้ป้าย' % (u, 'ไม่มีป้ายเดิมให้แก้' if u in recs else 'ไม่เจอในข้อมูล'))

    # ---- 5) era ของแถวที่ไม่ใช่ legacy (สัญญาข้อมูลข้อ 8: ตารางหลักใช้เฉพาะรอบที่ "ประกาศเฟิร์มแวร์" ตอนเริ่มรอบ)
    for uid in order:
        r = recs[uid]
        if r.get('era'):
            continue                                   # uid เดียวกับแถว legacy → ใช้ยุคของ legacy
        fw, fsrc = r.get('firmware_b1'), r.get('firmware_source')
        # ไฟล์รุ่นแรกของ Code_16 ไม่มี firmware_source: ป้ายเป็นค่าตอนส่งออก → เชื่อได้เฉพาะเมื่อเบราว์เซอร์เปิดอยู่ตอนรอบเริ่ม
        declared = bool(fw) and (fsrc == 'run_start' or (fsrc is None and r.get('config_source') == 'run_start'))
        if r['source_kind'] == 'board_csv':
            why = 'มาจาก board/results.csv อย่างเดียว (ไม่มีไฟล์รอบ .json → ไม่มีป้ายเฟิร์มแวร์)'
        elif r['epoch'] <= 0:
            why = 'บอร์ดยังไม่มีนาฬิกาตอนบันทึก (epoch = 0)'
        elif not fw or fsrc == 'none':
            why = 'ไฟล์รอบไม่มีป้ายเฟิร์มแวร์ตอนเริ่มรอบ (firmware_source = none: ไม่ได้เปิดหน้าเว็บค้างไว้ตอนทดลอง)'
        elif not declared:
            why = 'ไฟล์รุ่นแรกของ Code_16: ป้ายเฟิร์มแวร์ "%s" เป็นค่าตอนส่งออก ไม่ใช่ตอนทดลอง' % fw
        elif r['epoch'] < FINAL_FW_SINCE:
            why = 'ป้ายเฟิร์มแวร์ "%s" ขัดกับเวลา (บันทึกก่อนมีโค้ด Test_14 — นาฬิกาเบราว์เซอร์ผิด?)' % fw
        else:
            why = ''
        r['era'] = 'unknown_fw' if why else 'final'
        r['era_note'] = why or ('ป้ายเฟิร์มแวร์ตอนเริ่มรอบ: %s' % fw)

    # ---- 6) exclusions
    xp = data_dir / 'exclusions.csv'
    ex = _read_exclusions(xp, ds) if xp.exists() else {}
    for u, (reason, who, date) in ex.items():
        hit = u in recs
        ds.exclusions.append((u, reason, who, date, hit))
        if hit:
            recs[u]['excluded'] = True
            recs[u]['exclude_reason'] = reason or '(ไม่ได้ใส่เหตุผล)'
        else:
            ds.warn('data/exclusions.csv มี uid %s แต่ไม่เจอรอบนี้ในข้อมูล' % u)

    # ---- 7) valid / in_main
    rows = []
    for uid in order:
        r = recs[uid]
        r.setdefault('excluded', False)
        r.setdefault('exclude_reason', '')
        r.setdefault('has_trace', False)
        r.setdefault('demo', False)
        endc = r.get('end_reason')
        r['valid'] = bool(endc in VALID_ENDS and not r['excluded'])
        why = ''
        if r['excluded']:
            why = 'ตัดออก: ' + r['exclude_reason']
        elif endc not in VALID_ENDS:
            why = 'จบแบบ %s (%s)' % (END_TH[endc] if endc is not None and 0 <= endc < len(END_TH) else '?', r.get('end_reason_name'))
        elif r['source_kind'] == 'legacy' or r['era'] in LEGACY_ERAS:
            why = 'ข้อมูลเก่า (%s) → หัวข้อ 7' % r['era']
        elif r['era'] != 'final':
            why = 'ไม่ทราบเวอร์ชันเฟิร์มแวร์ → หัวข้อ 7'
        elif r['test_group'] == 'move':
            why = 'วิ่งทางเดียวแบบเก่า (move)'
        elif r['demo'] and not include_demo:
            why = 'ข้อมูลจำลอง (demo)'
        r['in_main'] = why == ''
        r['not_main_reason'] = why
        rows.append(r)
    ds.runs = _to_frame(rows)
    return ds


FRAME_COLS = [
    'uid', 'source_kind', 'sources', 'era', 'era_note', 'firmware_b1', 'firmware_source', 'web_build', 'protocol', 'exporter', 'demo',
    'epoch', 'time_local', 'run_id', 'row_no', 'mode', 'anti_sway', 'test', 'test_group', 'swung', 'sync', 'wait', 'opts',
    'mass_g', 'rope_mm', 'trips', 'trial', 'dist_mm', 'vmax_mms', 'amax_mms2', 'profile_s', 'max_swing_moving_deg',
    'max_swing_after_deg', 'settle_s', 'settle_type', 'settle_type_name', 'total_s', 'thr_deg', 'final_err_mm',
    'overshoot_mm', 'max_accel_mms2', 'end_reason', 'end_reason_name', 'soft_limit', 'start_amp_deg', 'still_at_s',
    'has_trace', 'trace_path', 'trace_note', 'trace_rows_json', 'trace_duration_json', 'trace_t0_wall_epoch', 'json_path', 'board_row',
    'legacy_file', 'legacy_row', 'config_source', 'hold_s', 'timeout_s', 'cmd_dwell_s', 'cmd_vmax_mms', 'cmd_amax_mms2',
    'cmd_thr_deg', 'cmd_trips', 'cmd_damp', 'cmd_tgt_mm', 'end_A_mm', 'end_B_mm',
    'cfg_spm', 'cfg_smin', 'cfg_smax', 'cfg_com', 'cfg_z1', 'cfg_wc', 'cfg_z2', 'cfg_alim', 'cfg_vlim', 'cfg_axis',
    'cfg_ginv', 'cfg_dinv', 'cfg_lim', 'cfg_ppr', 'cfg_rpm', 'cfg_emar', 'cfg_ts', 'cfg_swmax', 'cfg_auto', 'cfg_cv',
    'cal_Lf_mm', 'cal_len_mm', 'cal_see_pct',
    'excluded', 'exclude_reason', 'valid', 'in_main', 'not_main_reason',
]
FLOAT_COLS = {'protocol', 'mass_g', 'rope_mm', 'trips', 'trial', 'dist_mm', 'vmax_mms', 'amax_mms2', 'profile_s',
              'max_swing_moving_deg', 'max_swing_after_deg', 'settle_s', 'total_s', 'thr_deg', 'final_err_mm',
              'overshoot_mm', 'max_accel_mms2', 'soft_limit', 'start_amp_deg', 'still_at_s', 'trace_rows_json',
              'trace_duration_json', 'trace_t0_wall_epoch', 'hold_s', 'timeout_s', 'cmd_dwell_s', 'cmd_vmax_mms', 'cmd_amax_mms2', 'cmd_thr_deg',
              'cmd_trips', 'cmd_damp', 'cmd_tgt_mm', 'end_A_mm', 'end_B_mm', 'cal_Lf_mm', 'cal_len_mm', 'cal_see_pct'} | \
    {'cfg_' + k for k in CFG_KEYS}
INT_COLS = {'epoch', 'run_id', 'row_no', 'mode', 'opts', 'settle_type', 'end_reason', 'board_row', 'legacy_row'}
BOOL_COLS = {'demo', 'swung', 'has_trace', 'excluded', 'valid', 'in_main'}


def _to_frame(rows):
    df = pd.DataFrame(rows, columns=FRAME_COLS) if rows else pd.DataFrame(columns=FRAME_COLS)
    for c in FRAME_COLS:
        if c in FLOAT_COLS:
            df[c] = pd.to_numeric(df[c], errors='coerce').astype('float64')
        elif c in INT_COLS:
            df[c] = pd.to_numeric(df[c], errors='coerce').astype('Int64')
        elif c in BOOL_COLS:
            df[c] = df[c].map(lambda v: bool(v) if v is not None and v == v else False).astype(bool)
        else:
            df[c] = df[c].astype(object).where(df[c].notna(), None)
    if len(df):
        df['_ord'] = df['era'].map(era_order)
        df = df.sort_values(['epoch', 'run_id', 'uid'], kind='mergesort').drop(columns='_ord').reset_index(drop=True)
    return df


# ------------------------------------------------------------------ trace
def load_trace(path):
    """อ่านไฟล์กราฟ 1 รอบ (13 คอลัมน์, UTF-8 มี/ไม่มี BOM, CRLF/LF) → DataFrame ตัวเลข
    - ไฟล์เก่าที่ไม่มีบางคอลัมน์ (to_a, theta_y_deg, amp_y_deg) ได้ NaN
    - คอลัมน์ 'segment': ถ้า t_s ย้อนกลับเกิน 0.5 s = เบราว์เซอร์ต่อรอบใหม่ที่ Run# ซ้ำเข้าไฟล์เดียวกัน → แยกเป็นคนละช่วง (0, 1, …)
    - ภายในแต่ละช่วงเรียงตาม t_s และตัดเวลาซ้ำ (แพ็กเก็ตสลับลำดับเล็กน้อยไม่ทำให้แตกช่วง)"""
    df = pd.read_csv(path, encoding='utf-8-sig')
    df.columns = [str(c).strip() for c in df.columns]
    miss = [c for c in TRACE_COLS[:8] if c not in df.columns]
    if miss:
        raise ValueError('ไม่ใช่ไฟล์กราฟของเครื่อง (ไม่มีคอลัมน์ %s)' % ', '.join(miss))
    for c in TRACE_COLS:
        if c not in df.columns:
            df[c] = np.nan
    df = df[TRACE_COLS].apply(pd.to_numeric, errors='coerce').astype('float64')
    df = df.dropna(subset=['t_s']).reset_index(drop=True)
    t = df['t_s'].to_numpy(float)
    seg = np.zeros(len(t), dtype=int)
    if len(t) > 1:
        seg[1:] = np.cumsum(np.diff(t) < -0.5)
    df['segment'] = seg
    df = df.sort_values(['segment', 't_s'], kind='mergesort')
    df = df.drop_duplicates(['segment', 't_s'], keep='first').reset_index(drop=True)
    return df


# ------------------------------------------------------------------ inventory (CLI)
def inventory_lines(ds):
    R = ds.runs
    L = []
    L.append('โฟลเดอร์ข้อมูล: %s' % ds.data_dir.as_posix())
    L.append('ไฟล์ข้อมูล %d ไฟล์ · run JSON %d · board CSV %d แถว (ใช้เพราะไม่มี JSON %d) · legacy %d แถว · ข้อมูลจำลองที่ข้าม %d'
             % (len(ds.manifest), ds.counts.get('run_json', 0), ds.counts.get('board_csv_rows', 0),
                ds.counts.get('board_csv_only', 0), ds.counts.get('legacy_rows', 0), ds.demo_dropped))
    L.append('รวม %d รอบ (uid ไม่ซ้ำ) · มีกราฟ %d · valid %d · เข้าตารางหลัก %d · ตัดออก %d'
             % (len(R), int(R['has_trace'].sum()) if len(R) else 0, int(R['valid'].sum()) if len(R) else 0,
                int(R['in_main'].sum()) if len(R) else 0, int(R['excluded'].sum()) if len(R) else 0))
    if len(R):
        L.append('')
        L.append('ตามยุคเฟิร์มแวร์:')
        for era, g in sorted(R.groupby('era'), key=lambda kv: era_order(kv[0])):
            e = g['epoch'][g['epoch'] > 0]
            L.append('  %-14s %4d รอบ (valid %d) · %s → %s · %s' % (era, len(g), int(g['valid'].sum()),
                                                               local_txt(e.min() if len(e) else 0),
                                                               local_txt(e.max() if len(e) else 0), era_label(era)))
        M = R[R['in_main']]
        L.append('')
        L.append('ข้อมูลหลัก (final, valid) ตามชนิด × ระบบ × มวล × เชือก:')
        if not len(M):
            L.append('  (ยังไม่มี)')
        for (tg, m, r), g in M.groupby(['test_group', 'mass_g', 'rope_mm']):
            L.append('  %-14s %4g g %4g mm : OFF %d · ON %d · มีกราฟ %d' % (tg, m, r, int((g['mode'] == 0).sum()),
                                                                          int((g['mode'] == 1).sum()), int(g['has_trace'].sum())))
    if ds.warnings:
        L.append('')
        L.append('คำเตือน (%d):' % len(ds.warnings))
        L.extend('  - ' + w for w in ds.warnings)
    return L


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description='สรุปข้อมูลการทดลองใน data/')
    ap.add_argument('--data-dir', default=str(DEFAULT_DATA))
    ap.add_argument('--include-demo', action='store_true', help='รวมข้อมูลจำลอง (ใช้ทดสอบเท่านั้น)')
    a = ap.parse_args(argv)
    ds = load_all(a.data_dir, include_demo=a.include_demo)
    print('\n'.join(inventory_lines(ds)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
