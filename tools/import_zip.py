# -*- coding: utf-8 -*-
"""นำเข้า ZIP ที่ดาวน์โหลดจากหน้าเว็บของเครื่อง (ปุ่ม "ชุดข้อมูล ZIP") เข้า data/ ของ repo นี้

ใช้แบบไหนก็ได้:
    python tools/import_zip.py                → ZIP ล่าสุด (gantry-data_*.zip) ในโฟลเดอร์ Downloads
    python tools/import_zip.py --all          → ทุก gantry-data_*.zip ใน Downloads (ไฟล์ที่มีแล้วข้ามเอง)
    python tools/import_zip.py a.zip b.zip    → ไฟล์ที่ระบุ

กฎ (ตรงกับตอนหน้าเว็บส่งขึ้น GitHub เอง):
  * data/runs/** = ข้อมูลดิบของแต่ละรอบ ถ้ามีไฟล์ชื่อนั้นแล้ว "ไม่เขียนทับ"
    ยกเว้นกรณีเดียว (เหมือนตอนหน้าเว็บส่งขึ้น GitHub): ZIP นำกราฟ (.csv) ของรอบที่ใน repo ยังไม่มีกราฟมาเพิ่ม
    → .json ของรอบนั้นเขียนทับได้ ถ้า .json เดิมไม่มีกราฟ (trace null) และผลของบอร์ด (result) ตรงกันทุกค่า ยกเว้น i
      (i = ลำดับแถวในบอร์ดตอนส่งออก เลื่อนเมื่อมีการลบแถวในบอร์ด จึงไม่ใช่ส่วนของผล)
  * data/board/results.csv + config.json = สำเนาล่าสุดจากบอร์ด → เขียนทับเฉพาะเมื่อ ZIP ใหม่กว่าของเดิม
    (ดูจาก epoch ล่าสุดในตารางผล) ไม่งั้นนำเข้า ZIP เก่าทีหลังจะทำให้ตารางย้อนกลับ · ประวัติทั้งหมดอยู่ใน git
  * ZIP จากโหมดจำลอง (demo) ไม่นำเข้า เว้นแต่ใส่ --allow-demo (ไว้ทดสอบเท่านั้น)
  * รับเฉพาะไฟล์ใต้ data/ ที่ชื่อปลอดภัย (กันไฟล์แปลก ๆ หลุดออกนอก repo)
"""
import argparse
import csv
import glob
import io
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOWNLOADS = os.path.join(os.path.expanduser('~'), 'Downloads')
VOLATILE = ('exported_at', 'exporter')          # ต่างกันได้ทุกครั้งที่ส่งออก ไม่นับว่าเนื้อข้อมูลต่าง

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')


def safe_name(n):
    parts = n.split('/')
    return (n.startswith('data/') and not n.endswith('/') and '\\' not in n and ':' not in n
            and all(p not in ('', '.', '..') for p in parts))


def max_epoch(csv_bytes):
    try:
        rows = csv.DictReader(io.StringIO(csv_bytes.decode('utf-8-sig')))
        return max((int(float(r.get('epoch') or 0)) for r in rows), default=0)
    except Exception:
        return -1


def same_run_json(a, b):
    try:
        ja, jb = json.loads(a.decode('utf-8-sig')), json.loads(b.decode('utf-8-sig'))
    except Exception:
        return a == b
    for j in (ja, jb):
        for k in VOLATILE:
            (j.get('source') or {}).pop(k, None)
    return ja == jb


def _result_wo_index(j):
    """result ของไฟล์รอบโดยไม่เอา i (ลำดับแถวในบอร์ด — เปลี่ยนเมื่อมีการลบแถว ไม่ใช่ตัวเลขผล)"""
    r = j.get('result')
    return {k: v for k, v in r.items() if k != 'i'} if isinstance(r, dict) else r


def upgradable(old, new):
    """JSON เดิมไม่มีกราฟ (trace null) แต่ของใหม่มีกราฟ และผลของบอร์ด (result) ตรงกันทุกค่ายกเว้น i → เขียนทับเพื่อเติมกราฟ/คำสั่ง/ค่าตั้งได้"""
    try:
        jo, jn = json.loads(old.decode('utf-8-sig')), json.loads(new.decode('utf-8-sig'))
    except Exception:
        return False
    return (jo.get('trace') is None and jn.get('trace') is not None and jo.get('uid') == jn.get('uid')
            and isinstance(jo.get('result'), dict) and _result_wo_index(jo) == _result_wo_index(jn))


def import_zip(path, allow_demo=False):
    st = {'new': 0, 'same': 0, 'kept': 0, 'board': 0, 'skipped': 0, 'upgraded': 0}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if 'DEMO_DATA_DO_NOT_USE.txt' in names and not allow_demo:
            print(f'  ข้าม {os.path.basename(path)}: เป็นข้อมูลจำลองจากโหมด demo')
            st['skipped'] = 1
            return st
        # รอบที่ ZIP นี้นำกราฟ (.csv) มาเพิ่มให้ (ใน repo ยังไม่มี .csv) → .json ของรอบนั้นเขียนทับได้ถ้าเป็นการ "เติมกราฟ" เท่านั้น
        csv_new = {n[:-4] for n in names if n.startswith('data/runs/') and n.endswith('.csv') and safe_name(n)
                   and not os.path.exists(os.path.join(ROOT, *n.split('/')))}
        board = {n: z.read(n) for n in names if n.startswith('data/board/') and safe_name(n)}
        cur = os.path.join(ROOT, 'data', 'board', 'results.csv')
        newer = 'data/board/results.csv' not in board or not os.path.exists(cur) or \
            max_epoch(board['data/board/results.csv']) >= max_epoch(open(cur, 'rb').read())
        for n in names:
            if n.endswith('/') or not n.startswith('data/'):
                continue
            if not safe_name(n):
                print('  ข้าม (ชื่อไฟล์ไม่ปลอดภัย):', n)
                continue
            data = z.read(n)
            dst = os.path.join(ROOT, *n.split('/'))
            if n.startswith('data/runs/'):
                if n.endswith('.json'):
                    try:
                        if json.loads(data.decode('utf-8-sig')).get('demo') and not allow_demo:
                            print('  ข้าม (ข้อมูล demo):', n)
                            continue
                    except Exception:
                        print('  เตือน: อ่าน JSON ไม่ได้ แต่ยังนำเข้าตามเดิม:', n)
                if os.path.exists(dst):
                    old = open(dst, 'rb').read()
                    if old == data or (n.endswith('.json') and same_run_json(old, data)):
                        st['same'] += 1
                    elif n.endswith('.json') and n[:-5] in csv_new and upgradable(old, data):
                        with open(dst, 'wb') as f:
                            f.write(data)
                        st['upgraded'] += 1
                    else:
                        st['kept'] += 1
                        print('  เตือน: มีไฟล์นี้อยู่แล้วแต่เนื้อไม่ตรงกัน → เก็บของเดิมไว้ (ข้อมูลดิบห้ามแก้):', n)
                    continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, 'wb') as f:
                    f.write(data)
                st['new'] += 1
            elif n.startswith('data/board/'):
                if not newer:
                    continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not os.path.exists(dst) or open(dst, 'rb').read() != data:
                    with open(dst, 'wb') as f:
                        f.write(data)
                    st['board'] += 1
        if not newer:
            print('  (ZIP นี้เก่ากว่าตารางผลใน repo → ไม่ทับ data/board/)')
    return st


def main():
    ap = argparse.ArgumentParser(description='นำเข้า ZIP จากหน้าเว็บเข้า data/')
    ap.add_argument('zips', nargs='*', help='ไฟล์ ZIP (ไม่ใส่ = ZIP ล่าสุดใน Downloads)')
    ap.add_argument('--all', action='store_true', help='นำเข้าทุก gantry-data_*.zip ใน Downloads')
    ap.add_argument('--allow-demo', action='store_true', help='ยอมนำเข้าข้อมูลจำลอง (ทดสอบเท่านั้น)')
    a = ap.parse_args()
    zips = a.zips or sorted(glob.glob(os.path.join(DOWNLOADS, 'gantry-data_*.zip')), key=os.path.getmtime)
    if not a.zips and not a.all:
        zips = zips[-1:]
    if not zips:
        print('ไม่เจอไฟล์ gantry-data_*.zip ใน', DOWNLOADS, '— กดปุ่ม "ชุดข้อมูล ZIP" ในหน้าเว็บก่อน')
        return 0
    tot = {'new': 0, 'same': 0, 'kept': 0, 'board': 0, 'skipped': 0, 'upgraded': 0}
    for p in zips:
        print('นำเข้า', p)
        try:
            st = import_zip(p, a.allow_demo)
        except zipfile.BadZipFile:
            print('  ไฟล์ ZIP เสีย ข้าม')
            continue
        for k in tot:
            tot[k] += st[k]
    print(f"สรุป: ไฟล์รอบใหม่ {tot['new']} · มีอยู่แล้ว {tot['same']} · เติมกราฟให้รอบเดิม {tot['upgraded']} · ไม่ทับ(เนื้อต่าง) {tot['kept']} · อัปเดต board {tot['board']} · ZIP demo ที่ข้าม {tot['skipped']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
