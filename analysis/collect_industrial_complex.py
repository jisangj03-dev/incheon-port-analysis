# -*- coding: utf-8 -*-
"""4번 축 뒤쪽 절반(산업단지) — 공공데이터포털 CSV 두 개를 받아 **집계와 판정만** 낸다.

**출처.** 기준은 `docs/산업단지_원천확인_선커밋_20261206.md`(S1~S7 · 파일 열기 전 커밋).
- 주 원천: 한국산업단지공단_전국산업단지현황통계_시도별현황 (포털 15085881 · 분기 · 이용허락 「제한 없음」)
- 교차 원천: 인천광역시_산업단지현황 (포털 15051655 · 연간 · 이용허락 「제한 없음」)

**무엇을 올리고 무엇을 안 올리나.** 원본 CSV 는 저장소에 안 들어간다(S6). 이 스크립트가 쓰는 것은
수도권 세 시도의 유형별 행(공단 공표 통계 그대로의 집계 단위) · 인천 교차 표(유형별 단지 수·입주업체 합) ·
출처 로그(해시·행 수)뿐이다. 개별 단지 이름은 쓰지 않는다. `--fetch`·`--src` 의 폴더는 **저장소 밖**이어야 한다.

    python analysis/collect_industrial_complex.py --fetch <저장소 밖 폴더>
    python analysis/collect_industrial_complex.py --src <그 폴더>
    python analysis/collect_industrial_complex.py --selftest

**내려받기 길.** 포털 화면의 「다운로드」 단추가 부르는 `selectFileDataDownload.do` 로 파일 번호(atchFileId)를
얻고 `fileDownload.do` 로 받는다(로그인 없음 · 2026-12-06 실측). 두 파일 모두 CP949 다.

**닿지 않는 곳.** 원천 값이 맞는지는 못 본다. 생산·수출·고용은 원천이 공표를 멈췄고(포털 유의사항) 여기서도 안 읽는다.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import io
import json
import os
import subprocess
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

SOURCES = {
    "kicox": {
        "이름": "한국산업단지공단_전국산업단지현황통계_시도별현황",
        "pk": "15085881", "dpk": "uddi:409dee0e-9b04-4fe2-92e1-f0e54acf7c65",
        "파일": "kicox_sido.csv",
        "머리": ["구분", "단지수(개)", "지정면적(천제곱미터)", "관리면적(천제곱미터)",
                 "산업시설구역_전체면적(천제곱미터)", "산업시설구역_분양대상(천제곱미터)",
                 "산업시설구역_분양(천제곱미터)", "산업시설구역_미분양(천제곱미터)",
                 "산업시설구역_분양률(퍼센트)", "입주업체(개)", "가동업체(개)"],
    },
    "incheon": {
        "이름": "인천광역시_산업단지현황",
        "pk": "15051655", "dpk": "uddi:85c6e9ed-bb85-4c9f-b9ec-ee9ad34b309b",
        "파일": "incheon_city.csv",
        "머리": ["구분", "산업단지명", "준공년도", "조성면적", "입주업체", "등록업체", "종업원", "관리기관"],
    },
}
TYPES = ["국가", "일반", "도시첨단", "농공"]
SUDO = ["서울", "인천", "경기"]
SIDO17 = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원",
          "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
# 인천시 파일의 「구분」 → 공단 유형
CITY_TYPE = {"국가산업단지": "국가", "일반산업단지": "일반", "도시첨단산업단지": "도시첨단", "농공단지": "농공"}

OUT_SUDO = os.path.join(HERE, "industrial_complex_sudo.csv")
OUT_CHECK = os.path.join(HERE, "industrial_complex_incheon_check.csv")
OUT_SRC = os.path.join(HERE, "industrial_complex_sources.csv")


def outside_repo(d):
    d = os.path.realpath(d)
    return not (d == REPO or d.startswith(REPO + os.sep))


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def curl(url, out=None, tries=4):
    for i in range(tries):
        cmd = ["curl", "-s", "-m", "90", "--fail", url] + (["-o", out] if out else [])
        p = subprocess.run(cmd, capture_output=True)
        if p.returncode == 0:
            return p.stdout
        time.sleep(2 * (i + 1))
    raise SystemExit(f"받기 실패({tries}회): {url}")


def fetch(outdir):
    if not outside_repo(outdir):
        raise SystemExit(f"저장소 안 폴더는 안 된다(S6 · 원본은 올리지 않는다): {outdir}")
    os.makedirs(outdir, exist_ok=True)
    for key, s in SOURCES.items():
        meta = json.loads(curl("https://www.data.go.kr/tcs/dss/selectFileDataDownload.do"
                               f"?publicDataPk={s['pk']}&publicDataDetailPk={s['dpk']}&fileDetailSn=1"))
        fid = meta.get("atchFileId")
        info = meta.get("dataSetFileDetailInfo", {})
        if not fid:
            raise SystemExit(f"{key}: 파일 번호를 못 얻었다")
        out = os.path.join(outdir, s["파일"])
        curl(f"https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={fid}&fileDetailSn=1&insertDataPrcus=N", out)
        with open(os.path.join(outdir, s["파일"] + ".meta.json"), "w", encoding="utf-8") as f:
            json.dump({"atchFileId": fid, "dataNm": info.get("dataNm"), "updtDt": info.get("updtDt"),
                       "stdrDe": info.get("stdrDe"), "orginlFileNm": meta.get("fileDataRegistVO", {}).get("orginlFileNm")},
                      f, ensure_ascii=False)
        print(f"  받음 {key}: {os.path.getsize(out):,} B  {sha256(out)[:16]}  {info.get('dataNm')}")


def read_csv(path, head):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit(f"인코딩을 못 읽었다: {path}")
    rows = list(csv.reader(io.StringIO(text)))
    if [h.strip() for h in rows[0]] != head:
        raise SystemExit(f"머리가 다르다(열이 바뀌었다 — 멈춘다): {rows[0]}")
    body = [r for r in rows[1:] if any(c.strip() for c in r)]
    return body, len(rows) - 1, enc


def num(s):
    s = str(s).replace(",", "").strip()
    return float(s) if s else 0.0


def split_kicox(label):
    """'  인천도시첨단  ' → ('인천', '도시첨단') · '인천소계' → ('인천', '소계')."""
    k = label.strip()
    for sd in SIDO17:
        if k.startswith(sd):
            rest = k[len(sd):]
            if rest in TYPES + ["소계"]:
                return sd, rest
    raise SystemExit(f"모르는 구분 꼴(멈춘다): {label!r}")


def judge(kicox_rows, city_rows):
    """S1~S4 판정. 반환 = (수도권 행, 교차 행, 판정 목록, 시도 합)."""
    H = SOURCES["kicox"]["머리"]
    tab = {}
    for r in kicox_rows:
        sd, ty = split_kicox(r[0])
        tab[(sd, ty)] = {h: num(v) for h, v in zip(H[1:], r[1:])}
    res = []
    # S1
    inc = {ty: tab[("인천", ty)] for ty in TYPES + ["소계"] if ("인천", ty) in tab}
    res.append(("S1 인천 행", bool(inc) and "소계" in inc,
                f"인천 행 {len(inc)}개(" + "·".join(inc) + ")" if inc else "인천 행 0 — 멈춘다"))
    if "소계" not in inc:
        return [], [], res, {}
    # S2 유형별 합 = 소계 (17 시도 전부 · 인천이 판정 대상)
    s2_bad = []
    for sd in SIDO17:
        sub = tab.get((sd, "소계"))
        if not sub:
            s2_bad.append(f"{sd} 소계 없음")
            continue
        for h, tol in (("단지수(개)", 0), ("지정면적(천제곱미터)", 1), ("입주업체(개)", 0), ("가동업체(개)", 0)):
            s = sum(tab[(sd, ty)][h] for ty in TYPES if (sd, ty) in tab)
            if abs(s - sub[h]) > tol:
                s2_bad.append(f"{sd} {h} 유형합 {s:g} ≠ 소계 {sub[h]:g}")
    inc_bad = [b for b in s2_bad if b.startswith("인천")]
    res.append(("S2 유형합=소계(인천)", not inc_bad, "인천 4열 일치" if not inc_bad else "; ".join(inc_bad)))
    res.append(("S2 참고 — 17개 시도 전부", None, "어긋남 0" if not s2_bad else "; ".join(s2_bad)))
    tot = {h: sum(tab[(sd, "소계")][h] for sd in SIDO17) for h in H[1:] if "률" not in h}
    # S3 인천 산술
    s3 = []
    for ty, v in inc.items():
        a, b, c = v["산업시설구역_분양(천제곱미터)"], v["산업시설구역_미분양(천제곱미터)"], v["산업시설구역_분양대상(천제곱미터)"]
        if abs(a + b - c) > 1:
            s3.append(f"{ty} 분양+미분양 {a + b:g} ≠ 분양대상 {c:g}")
        if c:
            rate = a / c * 100
            if abs(rate - v["산업시설구역_분양률(퍼센트)"]) > 0.1:
                s3.append(f"{ty} 분양률 표기 {v['산업시설구역_분양률(퍼센트)']:g}% · 계산 {rate:.2f}%")
        if v["가동업체(개)"] > v["입주업체(개)"]:
            s3.append(f"{ty} 가동 {v['가동업체(개)']:g} > 입주 {v['입주업체(개)']:g}")
    res.append(("S3 산술(인천)", not s3, "어긋남 0" if not s3 else "; ".join(s3)))
    # S4 교차
    city = {}
    for r in city_rows:
        ty = CITY_TYPE.get(r[0].strip())
        if ty is None:
            raise SystemExit(f"인천시 파일의 모르는 구분(멈춘다): {r[0]!r}")
        c = city.setdefault(ty, {"단지수": 0, "입주업체": 0.0})
        c["단지수"] += 1
        c["입주업체"] += num(r[4])
    cross = []
    for ty in TYPES + ["소계"]:
        k = inc.get(ty)
        if ty == "소계":
            cn = sum(v["단지수"] for v in city.values())
            ce = sum(v["입주업체"] for v in city.values())
        else:
            cn = city.get(ty, {}).get("단지수", 0)
            ce = city.get(ty, {}).get("입주업체", 0)
        if not k and not cn:
            continue
        cross.append({"유형": ty,
                      "공단_단지수": int(k["단지수(개)"]) if k else 0,
                      "인천시_단지수": cn,
                      "공단_입주업체": int(k["입주업체(개)"]) if k else 0,
                      "인천시_입주업체": int(ce)})
    t = cross[-1]
    d_n = t["인천시_단지수"] - t["공단_단지수"]
    d_e = (t["인천시_입주업체"] - t["공단_입주업체"]) / t["공단_입주업체"] * 100
    ok = abs(d_n) <= 3 and abs(d_e) <= 10
    res.append(("S4 교차(인천시 2024-12-31 ↔ 공단 2026-06-30)", ok,
                f"단지 수 차 {d_n:+d}(기준 ±3) · 입주업체 합 차 {d_e:+.1f}%(기준 ±10%) → "
                + ("크게 어긋나지 않음" if ok else "어긋남 — 원인 [미확인]")))
    sudo = []
    for sd in SUDO:
        for ty in TYPES + ["소계"]:
            if (sd, ty) in tab:
                v = tab[(sd, ty)]
                sudo.append({"시도": sd, "유형": ty, **{h: (f"{v[h]:g}") for h in H[1:]}})
    return sudo, cross, res, tot


def write_csv(path, rows, comment):
    with open(path, "w", encoding="utf-8", newline="") as f:
        for c in comment:
            f.write(f"# {c}\n")
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def run(srcdir):
    if not outside_repo(srcdir):
        raise SystemExit(f"저장소 안 폴더는 안 된다: {srcdir}")
    k = SOURCES["kicox"]
    c = SOURCES["incheon"]
    kp, cp = os.path.join(srcdir, k["파일"]), os.path.join(srcdir, c["파일"])
    krows, kn, kenc = read_csv(kp, k["머리"])
    crows, cn, cenc = read_csv(cp, c["머리"])
    meta = {}
    for key, s in SOURCES.items():
        mp = os.path.join(srcdir, s["파일"] + ".meta.json")
        meta[key] = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    sudo, cross, res, tot = judge(krows, crows)
    print("== 판정(선커밋 S1~S4) ==")
    for name, ok, msg in res:
        mark = "참고" if ok is None else ("통과" if ok else "어긋남")
        print(f"  [{mark}] {name}: {msg}")
    if not sudo:
        return 1
    print(f"  17개 시도 소계 합: 단지 {tot['단지수(개)']:g} · 지정면적 {tot['지정면적(천제곱미터)']:,.0f}천㎡ · "
          f"입주 {tot['입주업체(개)']:g} · 가동 {tot['가동업체(개)']:g} (2개 시도에 걸친 단지 중복 포함 — 원천 유의사항)")
    today = datetime.date.today().isoformat()
    write_csv(OUT_SUDO, sudo, [
        f"출처: {k['이름']}_20260630(공공데이터포털 {k['pk']} · 이용허락 제한 없음) — 수도권 세 시도 행만 옮겼다",
        f"내려받은 날: {today} · 기준일 2026-06-30(26년 2분기) · 면적 천㎡ · 분양률은 원천이 정수로 반올림해 낸 값",
        "2개 시도에 걸친 단지는 각 시도에 한 번씩 든다(원천 유의사항) — 세 시도를 더하면 겹칠 수 있다"])
    write_csv(OUT_CHECK, cross, [
        f"교차(S4): 공단 시도별현황 인천(기준 2026-06-30) ↔ {c['이름']}_20241231(포털 {c['pk']})",
        "인천시 파일의 조성면적은 단위 표기가 없어 맞대지 않았다(S4) · 단지 이름은 옮기지 않았다"])
    with open(OUT_SRC, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["출처", "포털번호", "파일명(포털)", "포털_수정일", "수집일", "원본SHA256", "원본행수", "빈행제외", "인코딩"])
        for key, p, n, body, enc in (("kicox", kp, kn, krows, kenc), ("incheon", cp, cn, crows, cenc)):
            s = SOURCES[key]
            w.writerow([s["이름"], s["pk"], meta[key].get("orginlFileNm", ""), (meta[key].get("updtDt") or "")[:10],
                        today, sha256(p), n, len(body), enc])
    for p in (OUT_SUDO, OUT_CHECK, OUT_SRC):
        print(f"  -> {os.path.relpath(p, REPO)}")
    return 0


def selftest():
    bad = []

    def check(name, cond):
        print(f"  {'통과' if cond else '실패'}  {name}")
        if not cond:
            bad.append(name)
    check("저장소 안 폴더를 거절한다", not outside_repo(os.path.join(REPO, "analysis")))
    check("저장소 밖 폴더는 받는다", outside_repo("/tmp/x-industrial"))
    check("구분 꼴 — 공백·소계", split_kicox("  인천소계  ") == ("인천", "소계"))
    check("구분 꼴 — 도시첨단", split_kicox("경기도시첨단") == ("경기", "도시첨단"))
    try:
        split_kicox("전국합계")
        check("모르는 구분이면 멈춘다", False)
    except SystemExit:
        check("모르는 구분이면 멈춘다", True)
    # 작은 가짜 표 — 인천만 · 합이 맞는 경우와 어긋나는 경우
    def row(lbl, n, a, e, o, sale=(10, 9, 1, 90)):
        return [lbl, str(n), str(a), str(a), "0", str(sale[0]), str(sale[1]), str(sale[2]), str(sale[3]), str(e), str(o)]
    good = [row("인천국가", 1, 10, 5, 4), row("인천일반", 2, 20, 7, 6), row("인천소계", 3, 30, 12, 10)]
    others = [row(f"{sd}소계", 0, 0, 0, 0, (0, 0, 0, 0)) for sd in SIDO17 if sd != "인천"]
    city = [["국가산업단지", "a", "1", "1", "5", "1", "1", "x"], ["일반산업단지", "b", "1", "1", "7", "1", "1", "x"],
            ["일반산업단지", "c", "1", "1", "0", "1", "1", "x"]]
    _, cross, res, _ = judge(good + others, city)
    r = {n: ok for n, ok, _ in res}
    check("합이 맞으면 S2 통과", r.get("S2 유형합=소계(인천)") is True)
    check("S3 산술 통과(분양 9 + 미분양 1 = 10 · 90%)", r.get("S3 산술(인천)") is True)
    check("S4 단지 수 0차 · 입주 0% → 통과", r.get("S4 교차(인천시 2024-12-31 ↔ 공단 2026-06-30)") is True)
    broken = [row("인천국가", 1, 10, 5, 6), row("인천일반", 2, 20, 7, 6), row("인천소계", 4, 30, 12, 10)]
    _, _, res2, _ = judge(broken + others, city)
    r2 = {n: ok for n, ok, _ in res2}
    check("소계 단지수가 다르면 S2 어긋남", r2.get("S2 유형합=소계(인천)") is False)
    check("가동 > 입주면 S3 어긋남", r2.get("S3 산술(인천)") is False)
    print(f"  {'전부 통과' if not bad else '실패 ' + str(len(bad))}")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fetch", metavar="DIR")
    ap.add_argument("--src", metavar="DIR")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.fetch:
        fetch(a.fetch)
        return 0
    if a.src:
        return run(a.src)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
