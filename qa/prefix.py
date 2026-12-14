"""숫자가 앞에 붙은 금액(5000커피·12000택시·4500스타벅스) 인식 + 단위/연도 보호 회귀 검증.

실제 Supabase 보관함(vault_key)은 절대 건드리지 않는다. 정적 서버 + mock localStorage만 쓴다.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/.libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8843
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 기대값: 이름, 금액, 종류
MUST_MONEY = [
    ("5000커피", "커피", 5000),
    ("12000택시", "택시", 12000),
    ("4500스타벅스", "스타벅스", 4500),
    ("5,000커피", "커피", 5000),
    ("편의점2300", "편의점", 2300),
    ("커피5000", "커피", 5000),
    ("스타벅스4500", "스타벅스", 4500),
    ("택시12000", "택시", 12000),
]
MUST_MONEY_VALUE_ONLY = ["5000커피 12000택시", "국민 5000커피"]

# 이름까지 맞아야 하는 여러 건 입력
MUST_MULTI = [
    ("5000커피 12000택시", ["커피 -5,000", "택시 -1.2만"]),
    ("커피5000 택시12000", ["커피 -5,000", "택시 -1.2만"]),
    ("커피 4500 택시 12000", ["커피 -4,500", "택시 -1.2만"]),
]

# 보호 확인(돈으로 잡히면 안 됨) + 사람 전용 관찰 목록
MUST_NOT_MONEY = [
    "2026년",
    "2026-12-15",
    "12월",
    "30롤",
    "300g",
    "1000ml",
    "2세트",
    "1.5L",
    "1000리터",
    "30롤짜리",
    "2026학년도",
    "12:30",
]
OBSERVE = [
    "1500원",
    "2026년 커피 5천",
    "1000ml 우유 2500",
    "휴지 30롤 1만",
    "GS25 4천5백",
    "아이폰15 120만",
    "손기택 2만 빌려줌",
    "국민 5000커피",
    "20000알바 5000커피",
    "010-1234-5678",
    "이마트24 3000",
    "5000대박",
]


def seed(budget, tx):
    data = {
        "acct:acc-kb": {"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                        "opening": 500000, "color": "#2461E7"},
        "budget:2026-12": str(budget),
        "meta.startedAt": "2026-12-01",
    }
    for i, (name, amt, typ, cat, date, hm) in enumerate(tx):
        data["tx:t%d" % i] = {"id": "t%d" % i, "name": name, "amount": amt, "type": typ, "cat": cat,
                              "date": date, "time": hm, "created": 1000 + i, "accountId": "acc-kb"}
    return {k: (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in data.items()}


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs, supabase, out = [], [], {}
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
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""",
                          seed(500000, [
                              ("커피", 4500, "out", "food", "2026-12-14", "08:20"),
                              ("커피", 4000, "out", "food", "2026-12-12", "08:10"),
                              ("스타벅스", 6500, "out", "food", "2026-12-09", "15:00"),
                              ("택시", 12000, "out", "transport", "2026-12-08", "23:10"),
                              ("GS25", 1800, "out", "food", "2026-12-13", "21:40"),
                              ("휴지", 3000, "out", "life", "2026-12-07", "11:00"),
                          ]))
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            def pv_of(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(260)
                return page.evaluate("""() => ({
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g,' ').trim(),
                    cls: document.querySelector('#preview').className,
                    btn: document.querySelector('#submitBtn').disabled ? 'disabled' : document.querySelector('#submitBtn').innerText.trim()
                })""")

            queries = MUST_MONEY_VALUE_ONLY + [q for q, _, _ in MUST_MONEY if q not in MUST_MONEY_VALUE_ONLY] + \
                [q for q, _ in MUST_MULTI] + MUST_NOT_MONEY + OBSERVE
            for q in dict.fromkeys(queries):
                out[q] = pv_of(q)

            page.fill("#entryInput", "5000커피")
            page.wait_for_timeout(300)
            page.screenshot(path=SHOTS + "/olb-prefix-5000coffee.png")
            page.fill("#entryInput", "12000택시")
            page.wait_for_timeout(300)
            page.screenshot(path=SHOTS + "/olb-prefix-12000taxi.png")
            page.fill("#entryInput", "1000ml 우유 2500")
            page.wait_for_timeout(300)
            page.screenshot(path=SHOTS + "/olb-prefix-1000ml.png")
            page.fill("#entryInput", "2026년 커피 5천")
            page.wait_for_timeout(300)
            page.screenshot(path=SHOTS + "/olb-prefix-2026nyeon.png")

            # 실제 기록까지 (5000커피 → 커피 -5,000원)
            page.fill("#entryInput", "5000커피")
            page.wait_for_timeout(300)
            try:
                page.click("#submitBtn", timeout=4000)
            except Exception as e:  # 기록 버튼이 잠겨 있으면(미인식) 건너뛴다
                out["saved_row"] = "CLICK-FAILED: " + str(e).splitlines()[0]
            page.wait_for_timeout(700)
            if "saved_row" in out:
                pass
            else:
                out["saved_row"] = page.evaluate("""() => {
                const r = document.querySelector('#recentRows .row');
                return r ? r.innerText.replace(/\\s+/g,' ').trim() : null; }""")
            page.screenshot(path=SHOTS + "/olb-prefix-saved.png")

            b.close()
    finally:
        srv.terminate()

    print(json.dumps(out, ensure_ascii=False, indent=1))
    print("console errors:", errs)
    print("supabase requests:", supabase)

    # ---- 판정 ----
    bad = []
    for q, name, amt in MUST_MONEY:
        got = out[q]["pv"]
        if amt is None:
            continue
        if ("-" + format(amt, ",") + "원") not in got or out[q]["btn"] == "disabled":
            bad.append("FAIL money: %r -> %r" % (q, got))
    for q in ["2026년", "2026-12-15", "12월", "30롤", "300g", "1000ml", "2세트", "1.5L", "1000리터", "30롤짜리", "2026학년도", "12:30"]:
        got = out[q]["pv"]
        if out[q]["btn"] != "disabled" and "금액을 못 찾았어요" not in got:
            bad.append("FAIL protect: %r -> %r" % (q, got))
    for q, wants in MUST_MULTI:
        got = out[q]["pv"]
        for w in wants:
            if w not in got:
                bad.append("FAIL multi name: %r (없음 %r) -> %r" % (q, w, got))
    print("VERDICT:", "OK" if not bad else "FAIL")
    for l in bad:
        print(" ", l)


if __name__ == "__main__":
    main()
