"""한 줄 가계부 12/14 개편 스모크 테스트.

실제 Supabase 보관함(vault_key)은 절대 건드리지 않는다.
정적 서버로 페이지만 띄우고(쿼리 ?k= 없음) localStorage에 mock 데이터만 심는다.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8799
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-14"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def seed():
    tx = [
        # id, name, amount, type, cat, date, time
        ("t1", "알바", 300000, "in", "income", "2026-12-14", "09:00"),
        ("t2", "치킨", 20000, "out", "food", "2026-12-14", "20:30"),
        ("t3", "버스", 1500, "out", "transport", "2026-12-13", "08:10"),
        ("t4", "스터디카페", 8000, "out", "fun", "2026-12-11", "19:00"),
        ("t5", "편의점", 4200, "out", "food", "2026-12-08", "21:40"),
        ("t6", "교재", 32000, "out", "life", "2026-12-02", "13:00"),
        ("t7", "치킨", 18000, "out", "food", "2026-11-20", "20:00"),
        ("t8", "버스", 3000, "out", "transport", "2026-11-14", "08:00"),
        ("t9", "옷", 45000, "out", "shop", "2026-11-10", "18:00"),
        ("t10", "커피", 4000, "out", "food", "2026-11-05", "10:00"),
    ]
    data = {
        "acct:acc-kb": {"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                        "opening": 500000, "color": "#2461E7"},
        "acct:acc-toss": {"id": "acc-toss", "name": "토스뱅크", "alias": "토스", "kind": "bank",
                          "opening": 80000, "color": "#12945F"},
        "budget:2026-12": "400000",
        "loan:ln-1": {"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                      "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 1},
        "meta.startedAt": "2026-12-01",
    }
    for i, (tid, name, amt, typ, cat, date, hm) in enumerate(tx):
        data["tx:" + tid] = json.dumps({
            "id": tid, "name": name, "amount": amt, "type": typ, "cat": cat,
            "date": date, "time": hm, "created": 1000 + i,
            "accountId": "acc-kb" if typ == "in" else "acc-toss",
        }, ensure_ascii=False)
    return data


def state_dump(page):
    return page.evaluate("""() => {
        const out = {};
        for (let i = 0; i < localStorage.length; i++) {
            const k = localStorage.key(i);
            out[k] = localStorage.getItem(k);
        }
        return out;
    }""")


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs, netfail = [], []
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/index.html" % PORT, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.on("requestfailed", lambda r: netfail.append(r.url))

            page.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")
            page.evaluate("""(data) => { localStorage.clear();
                Object.keys(data).forEach(k => localStorage.setItem(k, data[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            page.screenshot(path=SHOTS + "/01-home.png")

            # --- 드로어 열기 (≡) ---
            page.click("#menuBtn")
            page.wait_for_timeout(600)
            d = page.evaluate("""() => {
                const dr = document.querySelector('#drawer');
                const r = dr.getBoundingClientRect();
                return { open: dr.classList.contains('open'), left: Math.round(r.left), width: Math.round(r.width),
                         radius: getComputedStyle(dr).borderRadius,
                         scrim: !document.querySelector('#drawerScrim').hidden,
                         bodyLock: document.body.style.overflow,
                         spend: document.querySelector('#dwSpend').textContent,
                         cmp: document.querySelector('#dwCmp').textContent.trim(),
                         name: document.querySelector('#dwName').textContent,
                         active: [...document.querySelectorAll('.dw-item.on')].map(b => b.textContent.trim()),
                         items: [...document.querySelectorAll('.dw-item .t')].map(b => b.textContent.trim()),
                         bars: [...document.querySelectorAll('.dw-bars rect')].map(r => +r.getAttribute('height')) };
            }""")
            print("DRAWER:", json.dumps(d, ensure_ascii=False))
            page.screenshot(path=SHOTS + "/02-drawer.png")
            page.mouse.click(370, 420)
            page.wait_for_timeout(450)

            # 메뉴 순서/이동 확인
            def click_dw(label):
                page.click(".dw-item:has-text('%s')" % label)
                page.wait_for_timeout(700)

            results = {}
            for label, sel in [("홈", '[data-dw-tab="home"]'),
                               ("통계", '[data-dw-tab="analysis"]'),
                               ("내역 관리", '[data-dw-tab="list"]')]:
                page.click("#menuBtn"); page.wait_for_timeout(500)
                page.click(sel); page.wait_for_timeout(800)
                results[label] = page.evaluate("""() => ({
                    home: !document.querySelector('#viewHome').hidden,
                    analysis: !document.querySelector('#viewAnalysis').hidden,
                    list: !document.querySelector('#viewList').hidden,
                    scrollY: Math.round(window.scrollY),
                    active: [...document.querySelectorAll('.dw-item.on')].map(b => b.getAttribute('data-dw-tab')),
                    closed: !document.querySelector('#drawer').classList.contains('open') })""")
            print("NAV:", json.dumps(results, ensure_ascii=False))

            # 달력: 분석 탭 + 달력으로 스크롤
            page.click("#menuBtn"); page.wait_for_timeout(500)
            page.click('[data-dw-tab="calendar"]')
            page.wait_for_timeout(1200)
            cal = page.evaluate("""() => {
                const g = document.querySelector('#calGrid').getBoundingClientRect();
                return { analysis: !document.querySelector('#viewAnalysis').hidden,
                         scrollY: Math.round(window.scrollY), calTop: Math.round(g.top),
                         hasCatBudget: document.body.innerText.includes('카테고리 예산'),
                         hasCompare: document.body.innerText.includes('지난달 이맘때'),
                         hasReport: document.querySelector('#reportCard') !== null,
                         hasCalDetail: document.body.innerText.includes('카테고리 상세') };
            }""")
            print("CALENDAR:", json.dumps(cal, ensure_ascii=False))
            page.screenshot(path=SHOTS + "/03-analysis-calendar.png")

            # 알림 설정
            page.click("#menuBtn"); page.wait_for_timeout(500)
            page.click('[data-dw-sheet="notify"]')
            page.wait_for_timeout(700)
            ntf = page.evaluate("""() => ({ open: !document.querySelector('[data-sheet=notify]').hidden,
                miss: document.querySelector('#ntfMiss').checked,
                budget: document.querySelector('#ntfBudget').checked,
                nospend: document.querySelector('#ntfNospend').checked })""")
            print("NOTIFY:", json.dumps(ntf, ensure_ascii=False))
            page.screenshot(path=SHOTS + "/04-notify.png")
            # 토글 하나 끄고 저장 확인
            page.click("#ntfNospend")
            page.wait_for_timeout(250)
            print("NTF STORE:", page.evaluate("localStorage.getItem('meta.ntf')"))
            page.click("[data-sheet=notify] .sheet-x")
            page.wait_for_timeout(400)

            # 설정 시트
            page.click("#menuBtn"); page.wait_for_timeout(500)
            page.click('[data-dw-sheet="menu"]')
            page.wait_for_timeout(700)
            st = page.evaluate("""() => ({ open: !document.querySelector('[data-sheet=menu]').hidden,
                title: document.querySelector('[data-sheet=menu] h3').textContent.trim(),
                hasTheme: !!document.querySelector('[data-theme-seg]'),
                hasBackup: !!document.querySelector('#backupBtn'),
                hasVault: !!document.querySelector('#menuVaultBtn'),
                items: [...document.querySelectorAll('[data-sheet=menu] .menu-item')].map(b => b.textContent.trim().split('\\n')[0]) })""")
            print("SETTINGS:", json.dumps(st, ensure_ascii=False))
            page.screenshot(path=SHOTS + "/05-settings.png")
            page.click("[data-sheet=menu] .sheet-x"); page.wait_for_timeout(350)

            # 도움말 / 앱 정보 / 프로필
            for label, sheet in [("도움말", "help"), ("앱 정보", "about")]:
                page.click("#menuBtn"); page.wait_for_timeout(500)
                page.click('[data-dw-sheet="%s"]' % sheet)
                page.wait_for_timeout(700)
                ok = page.evaluate("(s) => !document.querySelector('[data-sheet='+s+']').hidden", sheet)
                print("SHEET", label, ok)
                page.screenshot(path=SHOTS + "/06-%s.png" % sheet)
                page.click("[data-sheet=%s] .sheet-x" % sheet); page.wait_for_timeout(350)

            page.click("#menuBtn"); page.wait_for_timeout(500)
            page.click(".dw-profile")
            page.wait_for_timeout(600)
            prof = page.evaluate("""() => ({ open: !document.querySelector('[data-sheet=profile]').hidden,
                name: document.querySelector('#profileName').value,
                me: document.querySelector('#meName').textContent })""")
            print("PROFILE:", json.dumps(prof, ensure_ascii=False))
            page.screenshot(path=SHOTS + "/07-profile.png")
            page.fill("#profileName", "강석")
            page.click("#profileSave")
            page.wait_for_timeout(600)
            print("NAME STORED:", page.evaluate("localStorage.getItem('meta.userName')"))
            page.click("#menuBtn"); page.wait_for_timeout(600)
            print("DRAWER NAME:", page.evaluate("document.querySelector('#dwName').textContent"))
            page.screenshot(path=SHOTS + "/08-drawer-name.png")

            # 바깥 오버레이 클릭으로 닫힘
            page.mouse.click(370, 420)
            page.wait_for_timeout(500)
            print("CLOSED BY SCRIM:", page.evaluate("!document.querySelector('#drawer').classList.contains('open')"))

            # 로그아웃 확인 창 (연결 안 된 상태)
            page.click("#menuBtn"); page.wait_for_timeout(500)
            page.click("#dwLogout"); page.wait_for_timeout(600)
            lo = page.evaluate("""() => ({ open: !document.querySelector('[data-sheet=logout]').hidden,
                desc: document.querySelector('#logoutDesc').textContent,
                btn: document.querySelector('#logoutDo').textContent,
                mode: document.querySelector('#logoutDo').dataset.mode })""")
            print("LOGOUT SHEET:", json.dumps(lo, ensure_ascii=False))
            page.screenshot(path=SHOTS + "/09-logout.png")
            page.click("[data-sheet=logout] .sheet-x"); page.wait_for_timeout(350)

            b.close()
    finally:
        srv.terminate()
    print("ERRORS:", errs)
    print("NETFAIL:", [u for u in netfail if "127.0.0.1" not in u])
    print("SHOTS:", SHOTS)


if __name__ == "__main__":
    main()
