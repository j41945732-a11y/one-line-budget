"""자연어 날짜 인식(어제·14일·12월 10일·12/14) + 기존 금액 파서 회귀 검증.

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

from playwright.sync_api import sync_playwright

PORT = 8851
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 기존 파서 회귀 — 미리보기에 이 글자가 보여야 한다
REGRESS = [
    ("커피5000", ["커피", "5,000"]),
    ("5000커피", ["커피", "5,000"]),
    ("GS25 4천5백", ["GS25", "4,500"]),
    ("휴지 30롤 1만", ["휴지 30롤", "10,000"]),
    ("월세 3백만원", ["월세", "3,000,000"]),
    ("손기택 만팔천", ["손기택", "18,000"]),
    ("노트북 120만 6개월", ["노트북", "6개월 할부"]),
    ("국민 다이소면도기5천 케뱅 피시방 1천", ["다이소면도기", "5,000", "피시방", "1,000"]),
    ("손기택 2만 빌림", ["빌린 돈 등록", "손기택"]),
]
# 1.8은 18,000원(날짜 아님)
MONEY_18 = "손기택 1.8"
# 날짜로 오인하면 안 되는 입력 (미리보기에 📅 없어야 함)
NOT_DATE = [
    "1.8",
    "2.5 커피",
    "GS25 4천5백",
    "휴지 30롤 1만",
    "노트북 120만 6개월",
    "2026년 커피 5천",
    "12월",
    "10.5 택시",
    "5000커피 12000택시",
]


# 점(.)으로 쓴 소수는 홀로 적으면 날짜가 아니라 금액이다 (요청: '1.25 이런거는 무조건 금액으로')
# 단, '12.14 커피 5천'·'2026.12.14 커피 5천'처럼 뒤에 내용이 이어지는 점 날짜는 날짜로 읽는다 (v1.4.6)
DOT_MONEY = [
    ("10.25", ["-102,500원"]),
    ("01.25", ["-12,500원"]),
    ("12.14", ["-121,400원"]),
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

            def add_month(iso, n):
                d0 = date.fromisoformat(iso)
                mm = d0.month - 1 + n
                yy = d0.year + mm // 12
                mm = mm % 12 + 1
                last = (date(yy + (mm // 12), mm % 12 + 1, 1) - timedelta(days=1)).day
                return "%04d-%02d-%02d" % (yy, mm, min(d0.day, last))
            # 'N일' — 오늘보다 큰 숫자면 지난달
            def on_day(n):
                yy, mm = y.year, y.month
                if n > y.day:
                    mm -= 1
                    if mm < 1:
                        mm, yy = 12, yy - 1
                return "%04d-%02d-%02d" % (yy, mm, n)
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            def pv_of(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(260)
                return page.evaluate("""() => ({
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                    cls: document.querySelector('#preview').className,
                    btn: document.querySelector('#submitBtn').disabled ? 'disabled'
                         : document.querySelector('#submitBtn').innerText.trim(),
                    dateOn: document.querySelector('#dateBtn').classList.contains('on'),
                    meta: document.querySelector('#qiMeta').hidden ? 'hidden' : 'shown'
                })""")

            def txs():
                return page.evaluate("""() => { const o = {};
                    for (let i = 0; i < localStorage.length; i++) {
                        const k = localStorage.key(i);
                        if (k.indexOf('tx:') === 0) o[k] = JSON.parse(localStorage.getItem(k));
                    } return o; }""")

            def loans_of():
                return page.evaluate("""() => { const o = {};
                    for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);
                        if (k.indexOf('loan:') === 0) o[k] = JSON.parse(localStorage.getItem(k)); }
                    return Object.values(o); }""")

            def submit(text):
                before = set(txs().keys())
                page.fill("#entryInput", text)
                page.wait_for_timeout(280)
                page.click("#submitBtn", timeout=4000)
                page.wait_for_timeout(650)
                after = txs()
                new = [after[k] for k in after if k not in before]
                new.sort(key=lambda t: (t.get("created") or 0))
                return new

            # ---------- 1) 미리보기만 보는 검사 ----------
            for q in [c[0] for c in REGRESS] + [MONEY_18, "오늘 치킨 2만"] + NOT_DATE + [c[0] for c in DOT_MONEY]:
                out[q] = pv_of(q)

            # ---------- 2) 날짜 인식 (미리보기) ----------
            DATE_PV = [
                ("어제 치킨 2만", ["📅 어제", "치킨", "-20,000원"]),
                ("그제 카페 4500", ["📅 " + (y - timedelta(days=2)).strftime("%-m월 %-d일"), "카페", "-4,500원"]),
                ("14일 다이소 5천", ["다이소", "-5,000원"]),
                ("12일 다이소 5천", ["📅 12월 12일", "다이소", "-5,000원"]),
                ("28일 치킨 2만", ["📅 11월 28일", "치킨", "-20,000원"]),
                ("12월 10일 택시 1.2", ["📅 12월 10일", "택시", "-12,000원"]),
                ("12/14 GS25 4천5백", ["GS25", "-4,500원"]),
                ("12.14 GS25 4천5백", ["📅 12월 14일", "GS25", "-4,500원"]),
                ("12.14 커피 5천", ["📅 12월 14일", "커피", "-5,000원"]),
                ("2026.12.14 커피 5천", ["📅 12월 14일", "커피", "-5,000원"]),
                ("14일날 다이소 5천", ["다이소", "-5,000원"]),
                ("12월 10일에 택시 1.2", ["📅 12월 10일", "택시", "-12,000원"]),
                ("어제 손기택 1.8", ["📅 어제", "손기택"]),
                ("어제 손기택 2만 빌림", ["📅 어제", "빌린 돈 등록"]),
                ("어제 노트북 120만 6개월", ["📅 어제", "6개월 할부"]),
                ("어제 치킨 2만 커피 5천", ["📅 어제", "치킨", "커피"]),
                ("어제 치킨 2만 13일 커피 5천", ["어제", "12월 13일", "치킨", "커피"]),
                ("어제 치킨 2만 14일 커피 5천", ["2건 감지", "치킨", "커피"]),
            ]
            for q, wants in DATE_PV:
                if q not in out:
                    out[q] = pv_of(q)
            # 날짜가 오늘이 아니면 날짜 배지가 뜨고, '날짜 오늘로' 안내는 감춰진다
            for q in ["어제 치킨 2만", "28일 치킨 2만", "12월 10일 택시 1.2"]:
                if out[q]["meta"] != "hidden":
                    pass
                if not out[q]["dateOn"]:
                    pass
            page.fill("#entryInput", "어제 치킨 2만")
            page.wait_for_timeout(320)
            page.screenshot(path=SHOTS + "/olb-date-yesterday.png")
            page.fill("#entryInput", "어제 치킨 2만 13일 커피 5천")
            page.wait_for_timeout(320)
            page.screenshot(path=SHOTS + "/olb-date-multi.png")
            page.fill("#entryInput", "12월 10일 택시 1.2")
            page.wait_for_timeout(320)
            page.screenshot(path=SHOTS + "/olb-date-1210.png")

            # ---------- 3) 실제 기록 날짜 ----------
            saved["어제 치킨 2만"] = submit("어제 치킨 2만")
            saved["14일 다이소 5천"] = submit("14일 다이소 5천")
            saved["그제 카페 4500"] = submit("그제 카페 4500")
            saved["28일 치킨 2만"] = submit("28일 치킨 2만")
            saved["12월 10일 택시 1.2"] = submit("12월 10일 택시 1.2")
            saved["12/14 GS25 4천5백"] = submit("12/14 GS25 4천5백")
            saved["12.14 GS25 4천5백"] = submit("12.14 GS25 4천5백")
            saved["2026.12.14 커피 5천"] = submit("2026.12.14 커피 5천")
            saved["어제 치킨 2만 커피 5천"] = submit("어제 치킨 2만 커피 5천")
            saved["어제 치킨 2만 13일 커피 5천"] = submit("어제 치킨 2만 13일 커피 5천")
            saved["어제 노트북 120만 6개월"] = submit("어제 노트북 120만 6개월")
            saved["어제 손기택 2만 빌림"] = submit("어제 손기택 2만 빌림")
            loans_borrow = loans_of()
            saved["치킨 2만 어제"] = submit("치킨 2만 어제")
            saved["오늘 치킨 2만"] = submit("오늘 치킨 2만")
            # 빚 정산(손기택 1.8 → 18,000) — 시드를 정산 전으로 되돌리고 확인
            page.evaluate("""() => { const k = 'loan:ln-1';
                const l = JSON.parse(localStorage.getItem(k));
                l.history = []; l.settled = false; delete l.settledAt;
                localStorage.setItem(k, JSON.stringify(l)); }""")
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            submit("어제 손기택 1.8")
            loans_after = loans_of()

            # ---------- 4) 달력으로 고른 날짜 vs 입력한 날짜 ----------
            page.click("#dateBtn")
            page.wait_for_timeout(500)
            page.fill("#entryDate", ago(5))
            page.click("#entryDateSave")
            page.wait_for_timeout(600)
            saved["(수동) 치킨 2만"] = submit("치킨 2만")
            saved["(수동+어제) 커피 5천"] = submit("어제 커피 5천")
            page.click("#dateBtn")
            page.wait_for_timeout(450)
            page.fill("#entryDate", today)
            page.click("#entryDateSave")
            page.wait_for_timeout(500)

            b.close()
    finally:
        srv.terminate()

    fills = lambda ts: [(t["name"], t["amount"], t["date"]) for t in ts]
    print(json.dumps({k: fills(v) for k, v in saved.items()}, ensure_ascii=False, indent=1))
    print("loans borrow:", json.dumps(loans_borrow, ensure_ascii=False))
    print("loans after settle:", json.dumps(loans_after, ensure_ascii=False))
    print("console errors:", errs)
    print("supabase requests:", supabase)

    # ---------- 판정 ----------
    bad = []
    for q, wants in REGRESS:
        for w in wants:
            if w not in out[q]["pv"]:
                bad.append("FAIL regress %r: 없음 %r -> %r" % (q, w, out[q]["pv"]))
        if out[q]["btn"] == "disabled":
            bad.append("FAIL regress %r: 기록 버튼 잠김" % q)
    if "18,000" not in out[MONEY_18]["pv"]:
        bad.append("FAIL 1.8 → 18,000원 아님: %r" % out[MONEY_18]["pv"])
    for q in NOT_DATE:
        if "📅" in out[q]["pv"]:
            bad.append("FAIL 날짜 오인 %r -> %r" % (q, out[q]["pv"]))
    for q, wants in DATE_PV:
        for w in wants:
            if w not in out[q]["pv"]:
                bad.append("FAIL date preview %r: 없음 %r -> %r" % (q, w, out[q]["pv"]))
        if out[q]["meta"] != "hidden":
            bad.append("FAIL date preview %r: '날짜 오늘로' 안내가 남아 있음" % q)
        if not out[q]["dateOn"]:
            bad.append("FAIL date preview %r: 달력 버튼이 켜지지 않음" % q)
    for q, wants in DOT_MONEY:
        for w in wants:
            if w not in out[q]["pv"]:
                bad.append("FAIL 소수 금액 %r: 없음 %r -> %r" % (q, w, out[q]["pv"]))
        if "📅" in out[q]["pv"] or out[q]["dateOn"]:
            bad.append("FAIL 소수 금액 %r: 날짜로 오인 -> %r" % (q, out[q]["pv"]))
    # 오늘로 읽히는 날짜에는 배지를 띄우지 않는다
    if "📅" in out["오늘 치킨 2만"]["pv"]:
        bad.append("FAIL '오늘'에 날짜 배지가 붙음")

    expect = {
        "어제 치킨 2만": [("치킨", 20000, ago(1))],
        "14일 다이소 5천": [("다이소", 5000, on_day(14))],
        "그제 카페 4500": [("카페", 4500, ago(2))],
        "28일 치킨 2만": [("치킨", 20000, on_day(28))],
        "12월 10일 택시 1.2": [("택시", 12000, "2026-12-10")],
        "12/14 GS25 4천5백": [("GS25", 4500, "2026-12-14")],
        "12.14 GS25 4천5백": [("GS25", 4500, "2026-12-14")],
        "2026.12.14 커피 5천": [("커피", 5000, "2026-12-14")],
        "어제 치킨 2만 커피 5천": [("치킨", 20000, ago(1)), ("커피", 5000, ago(1))],
        "어제 치킨 2만 13일 커피 5천": [("치킨", 20000, ago(1)), ("커피", 5000, "2026-12-13")],
        "어제 노트북 120만 6개월": [("노트북 (1/6)", 200000, ago(1)),
                                ("노트북 (2/6)", 200000, add_month(ago(1), 1)),
                                ("노트북 (3/6)", 200000, add_month(ago(1), 2))],
        "(수동) 치킨 2만": [("치킨", 20000, ago(5))],
        "(수동+어제) 커피 5천": [("커피", 5000, ago(1))],
        "치킨 2만 어제": [("치킨", 20000, ago(1))],
        "오늘 치킨 2만": [("치킨", 20000, today)],
    }
    for q, wants in expect.items():
        got = fills(saved.get(q) or [])
        if len(got) < len(wants) or (q != "어제 노트북 120만 6개월" and len(got) != len(wants)):
            bad.append("FAIL save %r: 건수 %d (기대 %d) %r" % (q, len(got), len(wants), got))
            continue
        for i, (nm, amt, dt) in enumerate(wants):
            if got[i] != (nm, amt, dt):
                bad.append("FAIL save %r [%d]: %r (기대 %r)" % (q, i, got[i], (nm, amt, dt)))

    bl = [l for l in loans_borrow if l.get("dir") == "borrow" and l.get("amount") == 20000]
    if not bl or bl[0].get("date") != ago(1):
        bad.append("FAIL 빌린 돈 등록 날짜: %r (기대 %s)" % (bl, ago(1)))
    ln = [l for l in loans_after if l.get("name") == "손기택" and l.get("amount") == 18000]
    hist = (ln[0].get("history") or []) if ln else []
    if not hist or hist[-1]["date"] != ago(1):
        bad.append("FAIL 빚 정산 날짜: %r (기대 %s)" % (hist, ago(1)))

    print("VERDICT:", "OK" if not bad else "FAIL")
    for l in bad:
        print(" ", l)


if __name__ == "__main__":
    main()
