"""붙여쓰기 금액 · 예산 100% 문구 · 자동완성 칩 중 에러 숨김 검증.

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

PORT = 8841
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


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

            def load(sd):
                page.goto(url, wait_until="load")
                page.evaluate("""(d) => { localStorage.clear();
                    Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", sd)
                page.reload(wait_until="load")
                page.wait_for_timeout(800)

            def pv_of(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(280)
                return page.evaluate("""() => ({
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g,' ').trim(),
                    cls: document.querySelector('#preview').className,
                    btn: document.querySelector('#submitBtn').disabled ? 'disabled' : document.querySelector('#submitBtn').innerText.trim(),
                    chips: [...document.querySelectorAll('#acRow .ac-chip')].map(c => c.innerText.replace(/\\s+/g,' ').trim()),
                    acHidden: document.querySelector('#acRow').hidden })""")

            # ---------- 1. 붙여쓰기 금액 (자동완성 칩이 떠도 금액으로 잡히는지 포함) ----------
            load(seed(500000, [
                ("커피", 4500, "out", "food", "2026-12-14", "08:20"),
                ("커피", 4000, "out", "food", "2026-12-12", "08:10"),
                ("스타벅스", 6500, "out", "food", "2026-12-09", "15:00"),
                ("택시", 12000, "out", "transport", "2026-12-08", "23:10"),
                ("GS25", 1800, "out", "food", "2026-12-13", "21:40"),
                ("휴지", 3000, "out", "life", "2026-12-07", "11:00"),
            ]))
            for q in ["커피5000", "스타벅스4500", "택시12000", "GS25 4천5백", "휴지 30롤 1만",
                      "다이소면도기5천", "편의점2300", "커피5000 택시12000"]:
                out["pv:" + q] = pv_of(q)
            # 회귀: 1~3자리 이름 속 숫자는 그대로 이름 (GS25 · 아이폰15 · 7세븐)
            for q in ["GS25", "GS25 1800", "아이폰15", "7세븐", "만팔천", "1.8", "손기택 2만 빌려줌",
                      "커피 4500 택시 12000", "2026년 12월 15일"]:
                out["reg:" + q] = pv_of(q)
            page.fill("#entryInput", "커피5000")
            page.wait_for_timeout(300)
            page.screenshot(path=SHOTS + "/olb-attached-5000.png")

            # ---------- 3. 자동완성 칩이 떠 있을 때 에러 문구 숨김 ----------
            out["ac_typing"] = pv_of("커")
            out["ac_nochip_err"] = pv_of("zzz")
            page.fill("#entryInput", "커")
            page.wait_for_timeout(300)
            page.screenshot(path=SHOTS + "/olb-ac-typing.png")

            # ---------- 2. 예산 딱 100% ----------
            load(seed(40000, [
                ("교재", 30000, "out", "life", "2026-12-02", "13:00"),
                ("커피", 10000, "out", "food", "2026-12-03", "08:20"),
            ]))
            out["bud100"] = page.evaluate("""() => {
                const el = document.querySelector('#budAlert');
                return { hidden: el.hidden, cls: el.className,
                         text: el.innerText.replace(/\\s+/g,' ').trim(),
                         hint: document.querySelector('#budgetHint').innerText.trim(),
                         allow: document.querySelector('#allowText').innerText.trim() }; }""")
            page.screenshot(path=SHOTS + "/olb-budget-100.png")

            # 넘으면 초과 문구
            load(seed(40000, [
                ("교재", 30000, "out", "life", "2026-12-02", "13:00"),
                ("커피", 10000, "out", "food", "2026-12-03", "08:20"),
                ("택시", 5000, "out", "transport", "2026-12-04", "23:10"),
            ]))
            out["bud105"] = page.evaluate("""() => {
                const el = document.querySelector('#budAlert');
                return { hidden: el.hidden, cls: el.className,
                         text: el.innerText.replace(/\\s+/g,' ').trim(),
                         allow: document.querySelector('#allowText').innerText.trim() }; }""")

            b.close()
    finally:
        srv.terminate()

    print(json.dumps(out, ensure_ascii=False, indent=1))
    print("console errors:", errs)
    print("supabase requests:", supabase)


if __name__ == "__main__":
    main()
