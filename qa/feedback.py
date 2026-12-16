"""한 줄 가계부 '💡 불편·메모통' QA.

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

PORT = 8801
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-16"
LIVE_BTN = "/workspace/downloads/olb-feedback-live-btn.png"
LIVE_SHEET = "/workspace/downloads/olb-feedback-live-sheet.png"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        FAILS.append(name)


def seed():
    tx = [
        # id, name, amount, type, cat, date, time
        ("t1", "알바", 300000, "in", "income", "2026-12-16", "09:00"),
        ("t2", "국민은행 → 케이뱅크", 50000, "trf", "etc", "2026-12-16", "18:19"),
        ("t3", "치킨", 20000, "out", "food", "2026-12-15", "20:30"),
        ("t4", "버스", 1500, "out", "transport", "2026-12-15", "08:10"),
        ("t5", "마트", 8000, "out", "life", "2026-12-15", "07:45"),
        ("t6", "스터디카페", 12000, "out", "fun", "2026-12-12", "19:00"),
        ("t7", "편의점", 12000, "out", "food", "2026-12-11", "21:40"),
    ]
    data = {
        "acct:acc-kb": {"id": "acc-kb", "name": "케이뱅크", "alias": "케이뱅크", "kind": "bank",
                        "opening": 690500, "color": "#2461E7"},
        "acct:acc-save": {"id": "acc-save", "name": "적금", "alias": "적금", "kind": "saving",
                          "opening": 268000, "color": "#12945F"},
        "budget:2026-12": "400000",
        "meta.startedAt": "2026-12-01",
        "meta.userName": "강석",
    }
    for i, (tid, name, amt, typ, cat, date, hm) in enumerate(tx):
        data["tx:" + tid] = json.dumps({
            "id": tid, "name": name, "amount": amt, "type": typ, "cat": cat,
            "date": date, "time": hm, "created": 1000 + i,
            "accountId": "acc-kb",
        }, ensure_ascii=False)
    return data


def note_seed(pairs):
    """pairs: [(id, text, created_ms, done), ...]"""
    out = {}
    for nid, text, created, done in pairs:
        out["note:" + nid] = json.dumps(
            {"id": nid, "text": text, "done": done, "created": created,
             "doneAt": created if done else 0}, ensure_ascii=False)
    return out


def dump(page):
    return page.evaluate("""() => {
        const out = {};
        for (let i = 0; i < localStorage.length; i++) {
            const k = localStorage.key(i);
            out[k] = localStorage.getItem(k);
        }
        return out;
    }""")


def notes_state(page):
    return page.evaluate("""() => {
        const btn = document.querySelector('#fbnBtn');
        const badge = document.querySelector('#fbnBadge');
        const rows = [...document.querySelectorAll('#fbList .fb-row')];
        const sheet = document.querySelector('[data-sheet=feedback]');
        const tab = document.querySelector('.tabbar').getBoundingClientRect();
        const r = btn.getBoundingClientRect();
        return {
            btnVisible: !!(btn.offsetWidth && btn.offsetHeight),
            btnOpacity: getComputedStyle(btn).opacity,
            btnAboveNav: Math.round(r.bottom) <= Math.round(tab.top) + 1,
            btnGap: Math.round(tab.top - r.bottom),
            btnBox: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
            label: btn.innerText.replace(/\\s+/g, ' ').trim(),
            badgeHidden: badge.hidden,
            badge: badge.textContent,
            sheetOpen: sheet ? !sheet.hidden : false,
            rows: rows.map(x => ({
                text: x.querySelector('.fb-tx').textContent,
                num: x.querySelector('.fb-num').textContent,
                done: x.classList.contains('done'),
                line: getComputedStyle(x.querySelector('.fb-tx')).textDecorationLine,
                color: getComputedStyle(x.querySelector('.fb-tx')).color,
                when: x.querySelector('.fb-when').textContent
            })),
            empty: !document.querySelector('#fbEmpty').hidden,
            toolsHidden: document.querySelector('#fbTools').hidden,
            copyDisabled: document.querySelector('#fbCopy').disabled,
            manualShown: !document.querySelector('#fbManual').hidden,
            toast: document.querySelector('#toast').classList.contains('show')
                ? document.querySelector('#toast').innerText.replace(/\\s+/g, ' ').trim() : ''
        };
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
                                locale="ko-KR", timezone_id="Asia/Seoul",
                                accept_downloads=True,
                                permissions=["clipboard-read", "clipboard-write"])
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.on("requestfailed", lambda r: netfail.append(r.url))

            page.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")
            page.evaluate("""(data) => { localStorage.clear();
                Object.keys(data).forEach(k => localStorage.setItem(k, data[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            # 1) 처음 상태: 배지 없음, 버튼 노출
            s = notes_state(page)
            check("버튼 노출", s["btnVisible"], s["btnBox"])
            check("버튼이 내비 바 위", s["btnAboveNav"], "gap=%spx" % s["btnGap"])
            check("배지 0개면 숨김", s["badgeHidden"], s["badge"])
            check("라벨", "불편·메모" in s["label"], s["label"])
            page.screenshot(path=SHOTS + "/01-home-light.png")

            # 2) 시트 열기
            page.click("#fbnBtn")
            page.wait_for_timeout(500)
            s = notes_state(page)
            check("시트 열림", s["sheetOpen"])
            check("시트 열리면 플로팅 버튼 감춤", s["btnOpacity"] == "0", s["btnOpacity"])
            check("빈 목록 안내", s["empty"] and len(s["rows"]) == 0)
            check("메모 없으면 복사 버튼 비활성", s["copyDisabled"])
            check("완료 항목 비우기 숨김", s["toolsHidden"])
            page.screenshot(path=SHOTS + "/02-sheet-empty-light.png")

            # 3) 담기 버튼으로 추가
            page.fill("#fbInput", "이체할 때 메모도 같이 적고 싶음")
            page.click("#fbAdd")
            page.wait_for_timeout(400)
            s = notes_state(page)
            check("담기 버튼으로 1개 추가", len(s["rows"]) == 1, s["rows"])
            check("배지 1", (not s["badgeHidden"]) and s["badge"] == "1", s["badge"])
            check("입력창 비워짐", page.eval_on_selector("#fbInput", "e => e.value") == "")

            # 4) Enter 키로 추가
            page.click("#fbInput")
            page.type("#fbInput", "고정지출 알림 시간 바꾸기")
            page.keyboard.press("Enter")
            page.wait_for_timeout(400)
            s = notes_state(page)
            check("Enter로 2개째 추가", len(s["rows"]) == 2, [r["text"] for r in s["rows"]])
            check("배지 2", s["badge"] == "2", s["badge"])
            check("최신이 위", s["rows"][0]["text"] == "고정지출 알림 시간 바꾸기", [r["text"] for r in s["rows"]])
            check("목록 번호 1·2", [r["num"] for r in s["rows"]] == ["1.", "2."], [r["num"] for r in s["rows"]])
            check("빈 목록 안내 사라짐", not s["empty"])
            page.screenshot(path=SHOTS + "/03-sheet-light.png")

            # 5) 체크 토글
            page.click("#fbList .fb-row:nth-child(1) .fb-ck")
            page.wait_for_timeout(350)
            s = notes_state(page)
            check("체크하면 배지 1", s["badge"] == "1", s["badge"])
            check("체크 표시·취소선", s["rows"][0]["done"] and "line-through" in s["rows"][0]["line"],
                  (s["rows"][0]["done"], s["rows"][0]["line"]))
            check("완료 항목 비우기 노출", not s["toolsHidden"])
            check("남은 항목 번호 다시 1.", s["rows"][1]["num"] == "1.", [r["num"] for r in s["rows"]])
            page.screenshot(path=SHOTS + "/04-sheet-checked-light.png")

            # 6) 복사 (클립보드 API)
            page.click("#fbCopy")
            page.wait_for_timeout(500)
            clip = page.evaluate("() => navigator.clipboard.readText()")
            check("복사 내용은 미체크만 번호순", clip == "1. 이체할 때 메모도 같이 적고 싶음", repr(clip))
            s = notes_state(page)
            check("복사 토스트", "복사했어요" in s["toast"], s["toast"])
            page.screenshot(path=SHOTS + "/05-copy-toast-light.png")

            # 7) 복사 폴백(클립보드 API·execCommand 둘 다 막히면 직접 복사 칸)
            page.evaluate("""() => {
                window.__origWrite = navigator.clipboard.writeText;
                window.__origExec = document.execCommand;
                navigator.clipboard.writeText = () => Promise.reject(new Error('blocked'));
                document.execCommand = () => false;
            }""")
            page.click("#fbCopy")
            page.wait_for_timeout(500)
            s = notes_state(page)
            check("폴백: 직접 복사 칸 노출", s["manualShown"], s["toast"])
            check("폴백 칸 내용", page.eval_on_selector("#fbManual", "e => e.value") == "1. 이체할 때 메모도 같이 적고 싶음")
            page.screenshot(path=SHOTS + "/06-copy-fallback-light.png")
            page.evaluate("""() => { navigator.clipboard.writeText = window.__origWrite; document.execCommand = window.__origExec; }""")

            # 8) 완료 항목 비우기 + 되돌리기
            page.click("#fbClear")
            page.wait_for_timeout(450)
            s = notes_state(page)
            check("완료 항목 비우기", len(s["rows"]) == 1 and s["rows"][0]["text"] == "이체할 때 메모도 같이 적고 싶음",
                  [r["text"] for r in s["rows"]])
            check("비우기 토스트·되돌리기", "비웠어요" in s["toast"], s["toast"])
            page.click("#toast [data-note-undo]")
            page.wait_for_timeout(450)
            s = notes_state(page)
            check("비우기 되돌리기", len(s["rows"]) == 2, [r["text"] for r in s["rows"]])

            # 9) 개별 삭제 + 되돌리기
            page.click("#fbList .fb-row:nth-child(1) .fb-del")
            page.wait_for_timeout(450)
            s = notes_state(page)
            check("개별 삭제", len(s["rows"]) == 1, [r["text"] for r in s["rows"]])
            check("삭제 토스트", "지웠어요" in s["toast"], s["toast"])
            page.click("#toast [data-note-undo]")
            page.wait_for_timeout(450)
            s = notes_state(page)
            check("삭제 되돌리기", len(s["rows"]) == 2, [r["text"] for r in s["rows"]])

            # 9-2) 체크를 풀어 둘 다 대기 상태로
            page.click("#fbList .fb-row:nth-child(1) .fb-ck")
            page.wait_for_timeout(350)
            s = notes_state(page)
            check("체크 취소하면 배지 2", s["badge"] == "2", s["badge"])

            # 10) 저장 확인
            data = dump(page)
            nkeys = sorted(k for k in data if k.startswith("note:"))
            check("localStorage에 저장", len(nkeys) == 2, nkeys)

            # 11) 새로 고침해도 남아 있는지
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            s = notes_state(page)
            check("새로 고침 후 유지", s["badge"] == "2" and not s["badgeHidden"], s["badge"])
            page.click("#fbnBtn")
            page.wait_for_timeout(450)
            s = notes_state(page)
            check("새로 고침 후 목록 2개", len(s["rows"]) == 2, [r["text"] for r in s["rows"]])

            # 12) JSON 백업에 메모가 들어가는지 (다운로드 가로채기)
            page.click("[data-sheet=feedback] .sheet-x")
            page.wait_for_timeout(300)
            try:
                with page.expect_download(timeout=6000) as dl:
                    page.evaluate("() => { document.querySelector('#menuBtn').click(); }")
                    page.wait_for_timeout(600)
                    page.evaluate("() => { document.querySelector('[data-dw-sheet=\"menu\"]').click(); }")
                    page.wait_for_timeout(600)
                    page.click("#backupBtn")
                path = dl.value.path()
                text = open(path, encoding="utf-8").read()
                obj = json.loads(text)
                got = [k for k in obj["data"] if k.startswith("note:")]
                check("백업 파일에 메모 포함", len(got) == 2, got)
            except Exception as e:
                check("백업 파일에 메모 포함", False, "download: %r" % (e,))

            # 13) 백업 복원으로 메모 되살리기 (메모만 지운 뒤 복원)
            page.evaluate("""() => {
                Object.keys(localStorage).filter(k => k.indexOf('note:') === 0)
                    .forEach(k => localStorage.removeItem(k));
            }""")
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            s = notes_state(page)
            check("메모 지운 상태", s["badgeHidden"], s["badge"])
            page.click("#menuBtn")
            page.wait_for_timeout(500)
            page.click('[data-dw-sheet="menu"]')
            page.wait_for_timeout(500)
            page.click("#restoreBtn")
            page.wait_for_timeout(300)
            page.fill("#restoreText", text)
            page.click("#restoreDo")
            page.wait_for_timeout(700)
            s = notes_state(page)
            check("백업 복원으로 메모 복구", (not s["badgeHidden"]) and s["badge"] == "2", s["badge"])
            page.screenshot(path=SHOTS + "/07-restore-light.png")

            # 14) 드로어가 열려 있을 때 버튼 감춤
            page.click("#menuBtn")
            page.wait_for_timeout(600)
            s = notes_state(page)
            check("드로어 열림 → 버튼 감춤", s["btnOpacity"] == "0", s["btnOpacity"])
            page.screenshot(path=SHOTS + "/08-drawer-light.png")
            page.mouse.click(370, 420)
            page.wait_for_timeout(400)

            # 15) 다크 테마
            page.evaluate("() => localStorage.setItem('theme','dark')")
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            s = notes_state(page)
            check("다크: 배지 유지", s["badge"] == "2", s["badge"])
            page.screenshot(path=SHOTS + "/09-home-dark.png")
            page.click("#fbnBtn")
            page.wait_for_timeout(500)
            page.screenshot(path=SHOTS + "/10-sheet-dark.png")
            check("다크 시트 열림", notes_state(page)["sheetOpen"])
            page.click("[data-sheet=feedback] .sheet-x")
            page.wait_for_timeout(300)
            page.evaluate("() => localStorage.setItem('theme','light')")
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            # 16) 최종 시안용 스크린샷 (시안과 같은 메모 2개 · 오후 3:20 / 어제)
            now = int(time.time() * 1000)
            yday = now - 24 * 3600 * 1000
            page.evaluate("""(data) => {
                Object.keys(localStorage).filter(k => k.indexOf('note:') === 0)
                    .forEach(k => localStorage.removeItem(k));
                Object.keys(data).forEach(k => localStorage.setItem(k, data[k]));
            }""", note_seed([
                ("n1", "이체할 때 메모도 같이 적고 싶음", now, False),
                ("n2", "고정지출 알림 시간 바꾸기", yday, False),
            ]))
            page.reload(wait_until="load")
            page.wait_for_timeout(1000)
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(300)
            page.screenshot(path=LIVE_BTN)
            s = notes_state(page)
            check("시안: 배지 2", (not s["badgeHidden"]) and s["badge"] == "2", s["badge"])
            page.click("#fbnBtn")
            page.wait_for_timeout(700)
            s = notes_state(page)
            check("시안: 시각 표기", s["rows"][0]["when"] == "(어제)" or s["rows"][1]["when"] == "(어제)",
                  [r["when"] for r in s["rows"]])
            page.screenshot(path=LIVE_SHEET)
            page.screenshot(path=SHOTS + "/11-live-sheet.png")

            # 17) 콘솔 에러·요청 실패
            check("콘솔/페이지 에러 0", len(errs) == 0, errs[:6])
            check("요청 실패 0", len(netfail) == 0, netfail[:6])
            b.close()
    finally:
        srv.terminate()
    print("\nFAILED:", FAILS if FAILS else "none")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
