"""소수점 두 자리 금액(1.25 → 12,500원) 인식 + 날짜/금액 회귀 검증.

실제 Supabase 보관함(vault_key)은 절대 건드리지 않는다.
정적 서버 + mock localStorage만 쓰고, vaultKey를 심지 않으므로 서버 요청 자체가 없다.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import date, timedelta

os.environ["LD_LIBRARY_PATH"] = "/workspace/.libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")
os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8861
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 미리보기 검사: (입력, 있어야 할 문구들, 없어야 할 문구들)
PREVIEWS = [
    # 소수점 두 자리 금액 (만 원 단위) — 위치·모양과 상관없이 무조건 금액
    ("1.25", ["-12,500원"], ["📅"]),
    ("치킨 1.25", ["치킨", "-12,500원"], ["📅"]),
    ("택시 1.25", ["택시", "-12,500원"], ["📅"]),
    ("치킨1.25", ["치킨", "-12,500원"], ["📅"]),
    ("1.25커피", ["커피", "-12,500원"], ["📅"]),
    ("1.25원", ["-12,500원"], ["📅"]),
    ("1.25만", ["-12,500원"], ["📅"]),
    ("어제 치킨 1.25", ["📅 어제", "치킨", "-12,500원"], []),
    ("2.15", ["-21,500원"], ["📅"]),
    ("3.20", ["-32,000원"], ["📅"]),
    ("0.45", ["-4,500원"], ["📅"]),
    ("12.5", ["-125,000원"], ["📅"]),
    # 점(.) 표기도 홀로 적으면 날짜가 아니라 금액 (10.25 = 102,500원)
    ("10.25", ["-102,500원"], ["📅"]),
    ("01.25", ["-12,500원"], ["📅"]),
    ("12.14", ["-121,400원"], ["📅"]),
    # 뒤에 내용이 이어지는 두 자리 월.일·연도.월.일은 날짜로 읽는다 (v1.4.6 수정)
    ("12.14 커피 0.45", ["📅 12월 14일", "커피", "-4,500원"], []),
    ("12.14 커피 5천", ["📅 12월 14일", "커피", "-5,000원"], ["121,400"]),
    ("2026.12.14 커피 5천", ["📅 12월 14일", "커피", "-5,000원"], ["20,261,200", "14원"]),
    # 명시적 날짜 + 소수점 금액
    ("12월 14일 커피 0.45", ["📅 12월 14일", "커피", "-4,500원"], []),
    ("12월 14일 치킨 1.25", ["📅 12월 14일", "치킨", "-12,500원"], []),
    ("12/14 치킨 1.25", ["📅 12월 14일", "치킨", "-12,500원"], []),
    # 기존 날짜 인식 유지
    ("12월 14일 GS25 4천5백", ["📅 12월 14일", "GS25", "-4,500원"], []),
    ("10월 5일 택시 5000", ["📅 10월 5일", "택시", "-5,000원"], []),
    ("12월 10일 택시 1.2", ["📅 12월 10일", "택시", "-12,000원"], []),
    ("12/14 GS25 4천5백", ["GS25", "-4,500원"], []),
    # 기존 한 자리 소수 금액 회귀
    ("1.8", ["-18,000원"], ["📅"]),
    ("2.5 커피", ["커피", "-25,000원"], ["📅"]),
    ("10.5 택시", ["택시", "-105,000원"], ["📅"]),
    # 수량·단위가 붙은 숫자는 그대로 수량 (금액 아님)
    ("우유 1.5L 3000", ["우유 1.5L", "-3,000원"], ["15,000"]),
]


def seed():
    data = {
        "acct:acc-kb": {"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                        "opening": 900000, "color": "#2461E7"},
        "budget:2026-12": "500000",
        "loan:ln-1": {"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                      "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 5},
        "meta.startedAt": "2026-12-01",
    }
    return {k: (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in data.items()}


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs, supabase, out, saved = [], [], {}, {}
    url = "http://127.0.0.1:%d/index.html" % PORT
    try:
        urllib.request.urlopen(url, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console.error: " + m.text) if m.type == "error" else None)
            page.on("request", lambda r: supabase.append(r.url) if "supabase.co" in r.url else None)

            page.goto(url, wait_until="load")
            today = page.evaluate("""() => { const d = new Date(), p = n => String(n).padStart(2, '0');
                return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); }""")
            y = date.fromisoformat(today)
            ago = lambda n: (y - timedelta(days=n)).isoformat()

            def this_year_on(month, day):
                iso = "%04d-%02d-%02d" % (y.year, month, day)
                if iso > today:
                    iso = "%04d-%02d-%02d" % (y.year - 1, month, day)
                return iso

            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            def pv_of(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(260)
                return page.evaluate("""() => ({
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                    btn: document.querySelector('#submitBtn').disabled ? 'disabled'
                         : document.querySelector('#submitBtn').innerText.trim(),
                    dateOn: document.querySelector('#dateBtn').classList.contains('on')
                })""")

            def txs():
                return page.evaluate("""() => { const o = {};
                    for (let i = 0; i < localStorage.length; i++) {
                        const k = localStorage.key(i);
                        if (k.indexOf('tx:') === 0) o[k] = JSON.parse(localStorage.getItem(k));
                    } return o; }""")

            def submit(text):
                before = set(txs().keys())
                page.fill("#entryInput", text)
                page.wait_for_timeout(280)
                page.click("#submitBtn", timeout=4000)
                page.wait_for_timeout(650)
                after = txs()
                new = [after[k] for k in after if k not in before]
                new.sort(key=lambda t: (t.get("created") or 0))
                return [(t["name"], t["amount"], t["date"]) for t in new]

            # ---------- 1) 미리보기 ----------
            for q, _, _ in PREVIEWS:
                out[q] = pv_of(q)

            page.fill("#entryInput", "치킨 1.25")
            page.wait_for_timeout(320)
            page.screenshot(path=SHOTS + "/olb-decimal-125.png")
            page.fill("#entryInput", "12월 14일 치킨 1.25")
            page.wait_for_timeout(320)
            page.screenshot(path=SHOTS + "/olb-decimal-dated-125.png")

            # ---------- 2) 실제 기록 ----------
            SAVE = [
                ("치킨 1.25", [("치킨", 12500, today)]),
                ("1.25", [("지출", 12500, today)]),
                ("택시 1.25", [("택시", 12500, today)]),
                ("1.25원", [("지출", 12500, today)]),
                ("어제 치킨 1.25", [("치킨", 12500, ago(1))]),
                ("2.15", [("지출", 21500, today)]),
                ("3.20", [("지출", 32000, today)]),
                ("10.25", [("지출", 102500, today)]),
                ("01.25", [("지출", 12500, today)]),
                ("12.14 커피 0.45", [("커피", 4500, this_year_on(12, 14))]),
                ("2026.12.14 커피 5천", [("커피", 5000, this_year_on(12, 14))]),
                ("12월 14일 커피 0.45", [("커피", 4500, this_year_on(12, 14))]),
                ("12/14 치킨 1.25", [("치킨", 12500, this_year_on(12, 14))]),
                ("12월 14일 GS25 4천5백", [("GS25", 4500, this_year_on(12, 14))]),
                ("10월 5일 택시 5000", [("택시", 5000, this_year_on(10, 5))]),
            ]
            for q, wants in SAVE:
                got = submit(q)
                saved[q] = got

            b.close()
    finally:
        srv.terminate()

    print(json.dumps({"preview": {k: v["pv"] for k, v in out.items()}, "saved": saved},
                     ensure_ascii=False, indent=1))
    print("console errors:", errs)
    print("supabase requests:", supabase)

    bad = []
    for q, wants, nots in PREVIEWS:
        r = out[q]
        if r["btn"] == "disabled":
            bad.append("FAIL preview %r: 기록 버튼 잠김 -> %r" % (q, r["pv"]))
        for w in wants:
            if w not in r["pv"]:
                bad.append("FAIL preview %r: 없음 %r -> %r" % (q, w, r["pv"]))
        for w in nots:
            if w in r["pv"]:
                bad.append("FAIL preview %r: 있으면 안 됨 %r -> %r" % (q, w, r["pv"]))
    for q, wants in SAVE:
        got = saved.get(q) or []
        if len(got) != len(wants):
            bad.append("FAIL save %r: 건수 %d (기대 %d) %r" % (q, len(got), len(wants), got))
            continue
        for i, exp in enumerate(wants):
            if got[i] != exp:
                bad.append("FAIL save %r [%d]: %r (기대 %r)" % (q, i, got[i], exp))
    if errs:
        bad.append("FAIL console/page errors: %r" % errs)
    if supabase:
        bad.append("FAIL supabase requests: %r" % supabase)

    print("VERDICT:", "OK" if not bad else "FAIL")
    for l in bad:
        print(" ", l)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
