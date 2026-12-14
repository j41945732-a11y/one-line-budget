"""토스트 되돌리기 · 로그아웃(연결된 상태, 네트워크 차단 스텁) · 다건 빚 등록 확인."""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8803
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-14"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

SEED = {
    "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                               "opening": 500000, "color": "#2461E7"}, ensure_ascii=False),
    "tx:t1": json.dumps({"id": "t1", "name": "치킨", "amount": 20000, "type": "out", "cat": "food",
                         "date": "2026-12-14", "time": "20:30", "created": 1, "accountId": "acc-kb"},
                        ensure_ascii=False),
    "budget:2026-12": "400000",
    "loan:ln-1": json.dumps({"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                             "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 1},
                            ensure_ascii=False),
    "meta.startedAt": "2026-12-01",
}


def set_input(page, text):
    page.fill("#entryInput", "")
    page.click("#entryInput")
    page.fill("#entryInput", text)
    page.wait_for_timeout(350)


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs, reqs = [], []
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/index.html" % PORT, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            # 서버(Supabase)로 나가는 요청은 전부 막는다 — 실제 보관함을 건드리지 않기 위해
            ctx.add_init_script("window.fetch = function(){ return Promise.reject(new Error('blocked-in-test')); };")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.on("request", lambda r: reqs.append(r.url) if "supabase" in r.url else None)
            page.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")
            page.evaluate("""(data) => { localStorage.clear();
                Object.keys(data).forEach(k => localStorage.setItem(k, data[k])); }""", SEED)
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            # ---- 토스트 ↩ 되돌리기 버튼 ----
            set_input(page, "손기택 2만 빌림")
            page.click("#submitBtn")
            page.wait_for_timeout(500)
            box = page.evaluate("""() => {
                const btn = document.querySelector('#toast [data-undo]');
                if (!btn) return null;
                const r = btn.getBoundingClientRect();
                const el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                return { rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
                         hit: el ? el.className : null,
                         pe: getComputedStyle(btn).pointerEvents,
                         z: getComputedStyle(document.querySelector('#toast')).zIndex,
                         toastBottom: getComputedStyle(document.querySelector('#toast')).bottom };
            }""")
            print("TOAST UNDO BOX:", json.dumps(box, ensure_ascii=False))
            if box:
                page.mouse.click(box["rect"][0] + box["rect"][2] / 2, box["rect"][1] + box["rect"][3] / 2)
                page.wait_for_timeout(800)
                print("UNDO VIA TAP -> loans:", page.evaluate(
                    "Object.keys(localStorage).filter(k=>k.startsWith('loan:')).length"),
                    "| toast:", page.evaluate("document.querySelector('#toast').innerText"))

            # ---- 다건: 일반 기록 + 빌림 ----
            set_input(page, "치킨 2만 손기택 2만 빌림")
            print("MULTI PREVIEW:", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"))
            page.click("#submitBtn")
            page.wait_for_timeout(800)
            print("MULTI TOAST:", page.evaluate("document.querySelector('#toast').innerText"))
            print("TX COUNT:", page.evaluate("Object.keys(localStorage).filter(k=>k.startsWith('tx:')).length"),
                  "LOANS:", page.evaluate("""() => Object.keys(localStorage).filter(k=>k.startsWith('loan:'))
                        .map(k=>{const l=JSON.parse(localStorage.getItem(k));return l.dir+':'+l.name+':'+l.amount})"""))
            page.screenshot(path=SHOTS + "/14-multi-loan.png")

            # ---- 다크 모드 드로어 ----
            page.evaluate("localStorage.setItem('theme','dark')")
            page.reload(wait_until="load")
            page.wait_for_timeout(900)
            page.click("#menuBtn")
            page.wait_for_timeout(700)
            print("DARK:", page.evaluate("""() => ({ theme: document.documentElement.getAttribute('data-theme'),
                drawerBg: getComputedStyle(document.querySelector('#drawer')).backgroundColor,
                cardBg: getComputedStyle(document.querySelector('.dw-spend')).backgroundImage.slice(0, 40) })"""))
            page.screenshot(path=SHOTS + "/15-drawer-dark.png")
            page.mouse.click(370, 500); page.wait_for_timeout(400)
            page.evaluate("localStorage.setItem('theme','light')")

            # ---- 로그아웃 (연결된 것으로 꾸미고, 네트워크는 스텁) ----
            page.evaluate("localStorage.setItem('meta.vaultKey','TESTtestKEY1234567890abcdef')")
            page.reload(wait_until="load")
            page.wait_for_timeout(900)
            print("SYNC LINE:", page.evaluate("document.querySelector('#syncText').textContent"))
            page.click("#menuBtn"); page.wait_for_timeout(600)
            print("SETTINGS NOTE:", page.evaluate("document.querySelector('#menuSyncNote').textContent"))
            page.click("#dwLogout"); page.wait_for_timeout(700)
            print("LOGOUT SHEET:", page.evaluate("""() => ({
                desc: document.querySelector('#logoutDesc').textContent,
                vault: document.querySelector('#logoutVault').textContent,
                count: document.querySelector('#logoutCount').textContent,
                btn: document.querySelector('#logoutDo').textContent,
                cancel: !document.querySelector('#logoutCancel').hidden })"""))
            page.screenshot(path=SHOTS + "/16-logout-connected.png")
            page.click("#logoutDo")
            page.wait_for_timeout(1000)
            print("AFTER LOGOUT KEY:", page.evaluate("localStorage.getItem('meta.vaultKey')"),
                  "| DATA KEYS:", page.evaluate("""() => Object.keys(localStorage).filter(k =>
                        /^(tx:|acct:|loan:|budget:|fav:|recur:|cats:|catbud:|learn:|goal:|alias:|trf:)/.test(k)).length"""),
                  "| toast:", page.evaluate("document.querySelector('#toast').innerText"),
                  "| undo:", page.evaluate("!!document.querySelector('#toast [data-undo]')"))
            page.screenshot(path=SHOTS + "/17-after-logout.png")

            # 되돌리기로 복구되는지
            page.click("#undoBtn")
            page.wait_for_timeout(900)
            print("UNDO AFTER LOGOUT -> DATA KEYS:", page.evaluate("""() => Object.keys(localStorage).filter(k =>
                        /^(tx:|acct:|loan:|budget:|fav:|recur:|cats:|catbud:|learn:|goal:|alias:|trf:)/.test(k)).length"""))

            # ---- 백업 JSON ----
            page.click("#menuBtn"); page.wait_for_timeout(600)
            page.click('[data-dw-sheet="menu"]'); page.wait_for_timeout(700)
            with page.expect_download(timeout=8000) as dl:
                page.click("#backupBtn")
            path = dl.value.path()
            size = os.path.getsize(path)
            print("BACKUP FILE:", os.path.basename(dl.value.suggested_filename), size, "bytes")
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            print("BACKUP KEYS:", list(doc.keys()), "| data keys:", len(doc.get("data", {})))

            # 복원 미리보기 (붙여넣기 -> 복원)
            page.click("#restoreBtn"); page.wait_for_timeout(300)
            page.fill("#restoreText", json.dumps(doc, ensure_ascii=False))
            page.click("#restoreDo")
            page.wait_for_timeout(900)
            print("RESTORE TOAST:", page.evaluate("document.querySelector('#toast').innerText"))
            print("SUPABASE REQUESTS:", len(reqs))

            b.close()
    finally:
        srv.terminate()
    print("ERRORS:", errs)
    print("SHOTS:", SHOTS)


if __name__ == "__main__":
    main()
