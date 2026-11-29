# -*- coding: utf-8 -*-
"""4번 축(물류단지·물류터미널) — 원본 엑셀을 받아 **집계만** 낸다.

**출처.** 국가물류통합정보센터(국토교통부) 「물류단지 현황」·「물류터미널 현황」.
화면의 「엑셀다운로드」 단추가 부르는 것과 같은 요청이다(로그인 없음 · POST `command=DWLOAD`).
공공데이터포털 15060952 「국토교통부_물류터미널및물류단지정보」가 이 화면을 원천으로 건다
(이용허락범위 「제한 없음」 · `docs/물류단지_원천확인_선커밋_20261004.md`).

**무엇을 올리고 무엇을 안 올리나.** 선커밋 P6 그대로 — 원본(시설명·시행자·주소·입점업체가 든 행)은
저장소에 안 들어간다. 이 스크립트가 쓰는 것은 시도별 개소·면적 합, 인천의 구별 개소·면적 합,
출처 로그(해시·행 수)뿐이다. `--fetch`·`--src` 의 폴더는 **저장소 밖**이어야 하고, 안이면 멈춘다.

    python analysis/collect_logistics_complex.py --fetch <저장소 밖 폴더>   # 원본 두 개 받기(재시도)
    python analysis/collect_logistics_complex.py --src <그 폴더>            # 집계 CSV 셋 쓰기
    python analysis/collect_logistics_complex.py --selftest

**닿지 않는 곳.** 원천의 값이 맞는지는 못 본다 — 화면의 「최종 업데이트일」이 물류단지 2024.10,
물류터미널 2021.12 다(2026-11-29 확인). 이 스크립트는 그 낡음을 고치지 못하고 적어 둘 뿐이다.
입주율·분양율·사업비 열은 집계에 넣지 않는다(선커밋 P7 — 분포·규모만 말한다).
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import hashlib
import os
import re
import subprocess
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

SOURCES = {
    "complex": {
        "이름": "국토교통부_물류단지 현황(국가물류통합정보센터)",
        "url": "https://nlic.go.kr/nlic/fmComplex0010.action",
        "파일": "complex.xls",
        "머리": ["물류시설명", "시행자", "주소", "총면적(㎡)"],
    },
    "terminal": {
        "이름": "국토교통부_물류터미널 현황(국가물류통합정보센터)",
        "url": "https://nlic.go.kr/nlic/fmTerminal0010.action",
        "파일": "terminal.xls",
        "머리": ["물류터미널명", "지역", "규모", "공사시행인가일"],
    },
}

OUT_SIDO = os.path.join(HERE, "logistics_complex_by_sido.csv")
OUT_GU = os.path.join(HERE, "logistics_complex_incheon_by_gu.csv")
OUT_SRC = os.path.join(HERE, "logistics_complex_sources.csv")

# 주소 첫 토막이 「경기」·「경기도」처럼 두 꼴로 섞여 있다(2026-11-29 실측). 한 이름으로 모은다.
SIDO = {
    "서울": "서울", "서울특별시": "서울", "부산": "부산", "부산광역시": "부산",
    "대구": "대구", "대구광역시": "대구", "인천": "인천", "인천광역시": "인천",
    "광주": "광주", "광주광역시": "광주", "대전": "대전", "대전광역시": "대전",
    "울산": "울산", "울산광역시": "울산", "세종": "세종", "세종특별자치시": "세종",
    "경기": "경기", "경기도": "경기", "강원": "강원", "강원도": "강원", "강원특별자치도": "강원",
    "충북": "충북", "충청북도": "충북", "충남": "충남", "충청남도": "충남",
    "전북": "전북", "전라북도": "전북", "전북특별자치도": "전북", "전남": "전남", "전라남도": "전남",
    "경북": "경북", "경상북도": "경북", "경남": "경남", "경상남도": "경남",
    "제주": "제주", "제주도": "제주", "제주특별자치도": "제주",
}
STATES = ["운영중", "건설중", "검증통과"]


def sido_of(addr):
    """주소 첫 토막 → 시도 약칭. 모르는 꼴이면 None(조용히 버리지 않는다 — 호출 쪽이 멈춘다)."""
    tok = str(addr).split()
    return SIDO.get(tok[0]) if tok else None


def gu_of(addr):
    """인천 주소의 둘째 토막(구·군). 원본 표기 그대로다 — 옛 이름(남구 등)을 고치지 않는다."""
    tok = str(addr).split()
    return tok[1] if len(tok) > 1 else ""


def read_xls(path):
    try:
        import xlrd  # 구형 .xls(CDFV2) — nlic 가 이 형식으로 준다
    except ImportError:
        raise SystemExit("xlrd 가 없다: pip install xlrd")
    sh = xlrd.open_workbook(path).sheet_by_index(0)
    head = [str(c).strip() for c in sh.row_values(0)]
    rows = []
    for r in range(1, sh.nrows):
        v = sh.row_values(r)
        if any(str(c).strip() for c in v):  # 머리 아래 빈 줄이 하나 있다
            rows.append(v)
    return head, rows


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def outside_repo(d):
    d = os.path.realpath(d)
    return not (d == REPO or d.startswith(REPO + os.sep))


def norm(s):
    return re.sub(r"\s+", "", str(s))


def aggregate(complex_rows, terminal_rows):
    """행 → (시도 집계, 인천 구 집계, 중복 수). 모르는 시도 꼴이 있으면 ValueError."""
    sido = collections.OrderedDict()

    def slot(name):
        return sido.setdefault(name, {
            "단지": 0, "단지면적": 0.0, "터미널": 0, "터미널규모": 0.0,
            **{s: 0 for s in STATES}, "기타상태": 0})

    gu = collections.OrderedDict()
    for r in complex_rows:
        s = sido_of(r[2])
        if s is None:
            raise ValueError("모르는 시도 표기(물류단지): %r" % (str(r[2])[:12],))
        d = slot(s)
        d["단지"] += 1
        d["단지면적"] += float(r[3])
        st = str(r[14]).strip()
        d[st if st in STATES else "기타상태"] += 1
        if s == "인천":
            g = gu.setdefault((gu_of(r[2]), "물류단지"), [0, 0.0])
            g[0] += 1
            g[1] += float(r[3])
    for r in terminal_rows:
        s = sido_of(r[1])
        if s is None:
            raise ValueError("모르는 시도 표기(물류터미널): %r" % (str(r[1])[:12],))
        d = slot(s)
        d["터미널"] += 1
        d["터미널규모"] += float(r[2])
        if s == "인천":
            g = gu.setdefault((gu_of(r[1]), "물류터미널"), [0, 0.0])
            g[0] += 1
            g[1] += float(r[2])
    dup_c = sum(v - 1 for v in collections.Counter(
        (norm(r[0]), norm(r[2])) for r in complex_rows).values() if v > 1)
    dup_t = sum(v - 1 for v in collections.Counter(
        (norm(r[0]), norm(r[1])) for r in terminal_rows).values() if v > 1)
    return sido, gu, (dup_c, dup_t)


def fetch(outdir):
    if not outside_repo(outdir):
        raise SystemExit("원본은 저장소 밖에 둔다(선커밋 P6) — 다른 폴더를 준다.")
    os.makedirs(outdir, exist_ok=True)
    ok = True
    for key, s in SOURCES.items():
        out = os.path.join(outdir, s["파일"])
        got = False
        for i in range(1, 9):  # 이 컨테이너에서 nlic 는 자주 끊긴다 — 재시도
            p = subprocess.run(
                ["curl", "-sS", "-L", "-m", "60", "-A", "Mozilla/5.0", "-X", "POST",
                 "-d", "command=DWLOAD&PAGE_CUR=1&S_GUBUN_NM=", "-o", out,
                 "-w", "%{http_code}", s["url"]],
                capture_output=True, text=True)
            if p.stdout.strip() == "200" and os.path.getsize(out) > 0:
                with open(out, "rb") as f:
                    magic = f.read(8)
                if magic.startswith(b"\xd0\xcf\x11\xe0"):  # CDFV2 — 엑셀이 아니라 오류 화면이 오면 거른다
                    got = True
                    break
            time.sleep(i * 2)
        print("%s  %s  %s" % ("받음" if got else "**못 받음**", s["파일"], s["url"]))
        ok = ok and got
    return 0 if ok else 1


def run(srcdir, basis_c, basis_t):
    if not outside_repo(srcdir):
        raise SystemExit("원본은 저장소 밖에 둔다(선커밋 P6) — 다른 폴더를 준다.")
    data = {}
    for key, s in SOURCES.items():
        path = os.path.join(srcdir, s["파일"])
        if not os.path.exists(path):
            raise SystemExit("원본이 없다: %s — 먼저 --fetch" % path)
        head, rows = read_xls(path)
        if head[:len(s["머리"])] != s["머리"]:
            raise SystemExit("열이 바뀌었다(%s): %r — 집계하지 않는다." % (s["파일"], head))
        data[key] = (path, head, rows)
    c_rows, t_rows = data["complex"][2], data["terminal"][2]
    sido, gu, dup = aggregate(c_rows, t_rows)
    today = datetime.date.today().isoformat()

    with open(OUT_SIDO, "w", encoding="utf-8", newline="") as f:
        f.write("# 출처: 국가물류통합정보센터(국토교통부) 물류단지 현황 · 물류터미널 현황 — 엑셀다운로드 원본을 시도로 묶었다\n")
        f.write("# 내려받은 날: %s · 원천 화면의 최종 업데이트일: 물류단지 %s · 물류터미널 %s · 면적 단위 ㎡(물류터미널 「규모」 열은 원본에 단위 표기가 없다)\n"
                % (today, basis_c, basis_t))
        w = csv.writer(f)
        w.writerow(["시도", "물류단지_개소", "물류단지_총면적합", "운영중", "건설중", "검증통과", "기타상태",
                    "물류터미널_개소", "물류터미널_규모합"])
        tot = [0, 0.0, 0, 0, 0, 0, 0, 0.0]
        for name in sorted(sido, key=lambda k: (-sido[k]["단지"], -sido[k]["터미널"], k)):
            d = sido[name]
            row = [d["단지"], d["단지면적"], d["운영중"], d["건설중"], d["검증통과"], d["기타상태"],
                   d["터미널"], d["터미널규모"]]
            tot = [a + b for a, b in zip(tot, row)]
            w.writerow([name] + [int(x) for x in row])
        w.writerow(["합계"] + [int(x) for x in tot])

    with open(OUT_GU, "w", encoding="utf-8", newline="") as f:
        f.write("# 인천 행만 · 구 이름은 원본 주소 표기 그대로(옛 이름 포함) · 면적 단위 ㎡ · 출처·날짜는 logistics_complex_sources.csv\n")
        w = csv.writer(f)
        w.writerow(["구", "종류", "개소", "면적합"])
        for (g, kind), (n, a) in gu.items():
            w.writerow([g, kind, n, int(a)])

    with open(OUT_SRC, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["출처", "URL", "원천_최종업데이트", "수집일", "원본SHA256", "원본행수", "인천행수", "중복행수", "열수"])
        for key, basis, d_n in (("complex", basis_c, dup[0]), ("terminal", basis_t, dup[1])):
            path, head, rows = data[key]
            col = 2 if key == "complex" else 1
            w.writerow([SOURCES[key]["이름"], SOURCES[key]["url"], basis, today, sha256(path), len(rows),
                        sum(1 for r in rows if sido_of(r[col]) == "인천"), d_n, len(head)])

    n_c, n_t = len(c_rows), len(t_rows)
    print("물류단지 %d행 · 물류터미널 %d행 · 시도 %d곳 · 인천 구 줄 %d · 중복 %d/%d"
          % (n_c, n_t, len(sido), len(gu), dup[0], dup[1]))
    print("쓴 것: %s · %s · %s" % tuple(os.path.relpath(p, REPO) for p in (OUT_SIDO, OUT_GU, OUT_SRC)))
    return 0


def selftest():
    fails = []

    def check(name, cond):
        if not cond:
            fails.append(name)

    c = [
        ["가 물류단지", "시행자A", "경기도 광주시 가동 1", 100.0, 1, 0, 0, 0, 0, 0, "", "", "", "", "운영중", ""],
        ["나 물류단지", "시행자B", "경기 이천시 나동 2", 200.0, 1, 0, 0, 0, 0, 0, "", "", "", "", "건설중", ""],
        ["다 물류단지", "시행자C", "인천 서구 다동 3", 50.0, 1, 0, 0, 0, 0, 0, "", "", "", "", "운영중", ""],
        ["다  물류단지", "시행자C", "인천 서구  다동 3", 50.0, 1, 0, 0, 0, 0, 0, "", "", "", "", "이상한값", ""],
    ]
    t = [["라터미널", "인천광역시 남구 라동 4", 30.0, "1999/01/01"],
         ["마터미널", "서울특별시 양천구 마동 5", 70.0, "1979/01/01"]]
    sido, gu, dup = aggregate(c, t)
    check("경기·경기도가 한 줄로 모인다", sido["경기"]["단지"] == 2 and sido["경기"]["단지면적"] == 300.0)
    check("인천광역시·인천이 한 줄로 모인다", sido["인천"]["단지"] == 2 and sido["인천"]["터미널"] == 1)
    check("상태를 센다", sido["경기"]["운영중"] == 1 and sido["경기"]["건설중"] == 1)
    check("모르는 상태는 기타로 세고 버리지 않는다", sido["인천"]["기타상태"] == 1)
    check("공백만 다른 이름·주소는 중복으로 센다", dup == (1, 0))
    check("인천 구 집계", gu[("서구", "물류단지")] == [2, 100.0] and gu[("남구", "물류터미널")] == [1, 30.0])
    check("개소 합 = 행 수", sum(d["단지"] for d in sido.values()) == len(c)
          and sum(d["터미널"] for d in sido.values()) == len(t))
    try:
        aggregate([["x", "y", "어딘가 모를곳 1", 1.0] + [0] * 10 + ["운영중", ""]], [])
        check("모르는 시도 표기에서 멈춘다", False)
    except ValueError:
        pass
    check("저장소 안 폴더를 거절한다", not outside_repo(os.path.join(REPO, "analysis")))
    check("저장소 밖 폴더는 받는다", outside_repo(os.path.join(os.path.dirname(REPO), "밖")))
    if fails:
        print("**실패** %d건: %s" % (len(fails), " · ".join(fails)))
        return 1
    print("통과")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fetch", metavar="DIR", help="원본 엑셀 두 개를 저장소 밖 폴더에 받는다")
    ap.add_argument("--src", metavar="DIR", help="받아 둔 원본 폴더 → 집계 CSV")
    ap.add_argument("--basis-complex", default="[미확인]", help="화면 메타정보의 최종 업데이트일(물류단지)")
    ap.add_argument("--basis-terminal", default="[미확인]", help="화면 메타정보의 최종 업데이트일(물류터미널)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    rc = 0
    if a.fetch:
        rc = fetch(a.fetch)
    if a.src and rc == 0:
        rc = run(a.src, a.basis_complex, a.basis_terminal)
    if not a.fetch and not a.src:
        ap.print_help()
    return rc


if __name__ == "__main__":
    sys.exit(main())
