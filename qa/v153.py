"""한 줄 가계부 v1.5.5 — 무료 음성 입력(Web Speech API) 검증 (iPhone 390×844).

SpeechRecognition을 mock해서 실제 마이크 없이 확인한다:
  0) 플레이스홀더 "치킨 2만, 어제 택시 5천" 이 390px 입력칸에서 잘리지 않음
  1) 마이크 버튼: 390 화면에서 44px 터치 영역 · 누르는 순간(0.4초 이내) '마이크 여는 중' 대기 표시
  2) 생명주기: 탭 직후 '마이크 여는 중…' → onstart/onaudiostart 후 빨간 펄스 + '듣는 중…'
     → onspeechstart '말소리 감지됨…' → onresult 후 '듣는 중…' 으로 복귀
  3) 말하는 중(interim) 입력칸 실시간 반영 → 최종(final) 입력칸·파싱 미리보기 갱신, 자동 저장 없음
  4) 한국어 수사 보정: '이천원'·'오천 원'·'만 오천원'·'일만 이천원'·'삼천오백원'·'저번주 일요일 노래방 이천원',
     끝 마침표/쉼표 제거
  5) 다시 탭해서 중단 (브라우저 stop 호출 · interim 만 있어도 다듬어 입력칸 유지 · 미리보기 갱신)
  6) 권한 거부(not-allowed) · no-speech · audio-capture · network 안내, 미지원 브라우저 안내
  7) 워치독 v1.5.5: onstart 4초 미발생 → abort + '시작 응답 없음' 안내
     / onstart 후 6초가 지나도 끊기지 않고 유지되다가 7초에 온 onresult 정상 반영
     / onstart 후 11초 speechstart 없음 → 즉시 abort 금지: rec.stop() 먼저 + 1.8초 flush 대기 → 그래도 없을 때만 abort + '소리 입력 없음'
     / flush 중 도착한 final·interim 은 살리고 경고 없이 정리
     / speechstart 후 12초 onresult 없음 → stop()+flush → abort / 결과가 오면 타이머 해제(누수 없음)
     / 연속 사용: 이전 세션이 살아 있으면 abort 로 정리 후 새 인스턴스 시작
  8) 확인 후 '기록하기' 한 번으로 저장 · 가로 넘침 0 · 콘솔·페이지 에러 0 · Supabase 요청 0
스크린샷: 기본 / 듣는 중 / 다크 듣는 중 → /workspace/downloads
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

PORT = 8904
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

MOCK_SR = r"""
(() => {
  const S = { instances: [], last: null, started: 0, stopped: 0, aborted: 0, errors: [], hold: false };
  window.__speech = S;
  class MockSpeechRecognition {
    constructor() {
      this.lang = ''; this.interimResults = false; this.continuous = null; this.maxAlternatives = 0;
      this.onstart = null; this.onaudiostart = null; this.onspeechstart = null; this.onspeechend = null;
      this.onresult = null; this.onerror = null; this.onend = null;
      S.instances.push(this); S.last = this;
    }
    start() {
      S.started++;
      this._active = true;
      if (!S.hold && this.onstart) this.onstart();
    }
    stop() {
      S.stopped++;
      this._active = false;
      if (S.endOnStop && this.onend) this.onend();
    }
    abort() {
      S.aborted++;
      this._active = false;
      if (this.onerror) this.onerror({ error: 'aborted' });
      if (this.onend) this.onend();
    }
  }
  window.SpeechRecognition = MockSpeechRecognition;
  window.webkitSpeechRecognition = MockSpeechRecognition;
  window.__speechFire = function(text, isFinal) {
    const rec = S.last; if (!rec || !rec.onresult) return false;
    const one = [{ transcript: text, confidence: 0.92 }]; one.isFinal = !!isFinal;
    const results = [one];
    rec.onresult({ resultIndex: 0, results: results });
    return true;
  };
  window.__speechError = function(code) {
    const rec = S.last;
    if (rec && rec.onerror) rec.onerror({ error: code });
    if (rec && rec.onend) rec.onend();
  };
  window.__speechEnd = function() {
    const rec = S.last;
    if (rec && rec.onend) rec.onend();
  };
  window.__speechEmit = function(name) {
    const rec = S.last; if (!rec || typeof rec[name] !== 'function') return false;
    rec[name](); return true;
  };
  window.__micText = function() {
    const m = document.querySelector('#micMsg'); if (!m) return '';
    const last = m.lastElementChild;
    return (last ? last.textContent : m.innerText).replace(/\s+/g, ' ').trim();
  };
})();
"""

NO_SR = r"""
(() => {
  try { delete window.SpeechRecognition; } catch (e) {}
  try { delete window.webkitSpeechRecognition; } catch (e) {}
  try { Object.defineProperty(window, 'SpeechRecognition', { value: undefined, configurable: true }); } catch (e) {}
  try { Object.defineProperty(window, 'webkitSpeechRecognition', { value: undefined, configurable: true }); } catch (e) {}
})();
"""


def seed(today):
    return {
        "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                                   "opening": 900000, "color": "#2461E7"}, ensure_ascii=False),
        "budget:" + today.strftime("%Y-%m"): "500000",
        "meta.startedAt": today.strftime("%Y-%m-01"),
    }


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    results, errs, supabase = [], [], []
    url = "http://127.0.0.1:%d/index.html" % PORT
    shots = {}

    def check(ok, name, detail=""):
        results.append((bool(ok), name, detail))

    try:
        urllib.request.urlopen(url, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()

            def new_page(init_script=None):
                ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                    is_mobile=True, has_touch=True, user_agent=UA,
                                    locale="ko-KR", timezone_id="Asia/Seoul")
                if init_script:
                    ctx.add_init_script(init_script)
                pg = ctx.new_page()
                pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
                pg.on("console", lambda m: errs.append("console.error: " + m.text) if m.type == "error" else None)
                pg.on("request", lambda r: supabase.append(r.url) if "supabase.co" in r.url else None)
                return ctx, pg

            ctx, page = new_page(MOCK_SR)
            page.goto(url, wait_until="load")
            today_s = page.evaluate("""() => { const d = new Date(), p = n => String(n).padStart(2, '0');
                return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); }""")
            today = date.fromisoformat(today_s)
            yesterday = (today - timedelta(days=1)).isoformat()
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed(today))
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            # ---------- 0) 기본 상태 스크린샷 ----------
            shots["default"] = os.path.join(SHOTS, "one-line-budget-v155-default.png")
            page.screenshot(path=shots["default"])
            check(os.path.getsize(shots["default"]) > 10000, "기본 상태 스크린샷 저장", shots["default"])

            # ---------- 1) 버전 · 버튼 · 터치 영역 ----------
            ver = page.evaluate("""() => { const el = document.querySelector('#aboutVer'); return el ? el.textContent : ''; }""")
            if ver.strip() in ('', '-'):
                page.click("#menuBtn"); page.wait_for_timeout(430)
                page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(520)
                ver = (page.text_content("#aboutVer") or "").strip()
                page.evaluate("""() => { document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); }); }""")
                page.wait_for_timeout(260)
                page.keyboard.press("Escape"); page.wait_for_timeout(260)
            check(ver == "v1.5.5", "버전 v1.5.5", ver)

            info = page.evaluate("""() => {
                const btn = document.querySelector('#micBtn');
                const box = btn.closest('.qi-box');
                const r = btn.getBoundingClientRect(), br = box.getBoundingClientRect();
                const d = document.querySelector('#dateBtn').getBoundingClientRect();
                const i = document.querySelector('#entryInput').getBoundingClientRect();
                const cs = getComputedStyle(btn);
                return { w: r.width, h: r.height, left: r.left, top: r.top, right: r.right, bottom: r.bottom,
                         boxL: br.left, boxT: br.top, boxR: br.right, boxB: br.bottom,
                         dateL: d.left, inputR: i.right, ta: cs.touchAction, svg: !!btn.querySelector('svg'),
                         label: btn.getAttribute('aria-label'), pressed: btn.getAttribute('aria-pressed'),
                         hidden: btn.hidden || cs.display === 'none' || cs.visibility === 'hidden' };
            }""")
            check(info["w"] >= 44 and info["h"] >= 44, "마이크 버튼 44px 이상 터치 영역", info)
            check(info["svg"] and not info["hidden"], "마이크 SVG 아이콘 · 기본 노출", info)
            check(info["ta"] == "manipulation", "마이크 버튼 touch-action manipulation", info["ta"])
            check(info["left"] >= info["boxL"] - 1 and info["right"] <= info["boxR"] + 1
                  and info["top"] >= info["boxT"] - 1 and info["bottom"] <= info["boxB"] + 1,
                  "마이크 버튼이 입력 바 안에 들어감", info)
            check(info["inputR"] <= info["left"] + 1 and info["right"] <= info["dateL"] + 1,
                  "마이크 버튼이 입력칸·달력 버튼과 겹치지 않음", info)
            check(info["label"] == "말로 입력" and info["pressed"] == "false", "마이크 버튼 초기 라벨/상태", info)

            # ---------- 1b) 플레이스홀더: 390px 입력칸에서 잘리지 않음 ----------
            ph = page.evaluate("""() => {
                const inp = document.querySelector('#entryInput');
                const cur = inp.getAttribute('placeholder') || '';
                const cs = getComputedStyle(inp);
                const c = document.createElement('canvas').getContext('2d');
                c.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
                const ls = parseFloat(cs.letterSpacing) || 0;
                const widthOf = t => c.measureText(t).width + ls * Math.max(0, t.length - 1);
                const prev = inp.value; inp.value = cur; const sw = inp.scrollWidth; inp.value = prev;
                return { ph: cur, textW: widthOf(cur), oldW: widthOf('치킨 2만, 어제 택시 5천 처럼 입력'),
                         scrollW: sw, inputW: inp.clientWidth };
            }""")
            check(ph["ph"] == "치킨 2만, 어제 택시 5천", "플레이스홀더 '치킨 2만, 어제 택시 5천'", ph["ph"])
            check(ph["textW"] <= ph["inputW"] and ph["oldW"] > ph["inputW"],
                  "플레이스홀더가 390px 입력칸에 잘리지 않음 (예전 문구는 초과)", ph)

            # ---------- 2) 탭 직후 '마이크 여는 중…' (onstart 를 미룬 mock) ----------
            page.evaluate("() => { window.__speech.hold = true; }")
            opening = page.evaluate("""() => {
                const btn = document.querySelector('#micBtn');
                const t0 = performance.now();
                btn.click();
                const ms = performance.now() - t0;
                const msg = document.querySelector('#micMsg');
                const cs = getComputedStyle(btn);
                return { ms, opening: btn.classList.contains('opening'), listening: btn.classList.contains('listening'),
                         boxOpening: btn.closest('.qi-box').classList.contains('opening'),
                         boxOn: btn.closest('.qi-box').classList.contains('listening'),
                         pressed: btn.getAttribute('aria-pressed'), label: btn.getAttribute('aria-label'),
                         msgHidden: msg.hidden, msgText: window.__micText(),
                         msgWait: msg.classList.contains('wait'), msgOn: msg.classList.contains('on'),
                         btnColor: cs.backgroundColor, anim: cs.animationName,
                         overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth };
            }""")
            check(opening["ms"] < 400, "탭→시각 피드백 0.4초 이내", opening["ms"])
            check(opening["opening"] and opening["boxOpening"] and opening["pressed"] == "true"
                  and opening["label"] == "말로 입력 멈추기" and not opening["listening"] and not opening["boxOn"],
                  "탭 직후 '여는 중' 상태(빨간 펄스 전 단계)", opening)
            check((not opening["msgHidden"]) and opening["msgText"] == "마이크 여는 중…"
                  and opening["msgWait"] and not opening["msgOn"], "탭 직후 문구 '마이크 여는 중…'", opening["msgText"])
            check(opening["anim"] == "micWait", "여는 중 대기 표시(빨간 펄스 아님 · micWait 점멸)", opening["anim"])
            check(opening["overflow"] <= 0, "여는 중 가로 넘침 0", opening["overflow"])
            page.wait_for_timeout(180)
            open_style = page.evaluate("""() => { const b = document.querySelector('#micBtn'), msg = document.querySelector('#micMsg');
                const cs = getComputedStyle(b), ms = getComputedStyle(msg);
                const probe = document.createElement('div'); probe.style.background = 'var(--fill)';
                document.body.appendChild(probe); const fill = getComputedStyle(probe).backgroundColor; probe.remove();
                const dp = document.createElement('div'); dp.style.background = 'var(--danger)';
                document.body.appendChild(dp); const danger = getComputedStyle(dp).backgroundColor; dp.remove();
                return { bg: cs.backgroundColor, fill: fill, danger: danger, msgBg: ms.backgroundColor,
                         overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth }; }""")
            check(open_style["bg"] == open_style["fill"] and open_style["bg"] != open_style["danger"]
                  and open_style["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") and open_style["overflow"] <= 0,
                  "여는 중 버튼 채움(회색 배경, 빨간 강조 아님)", open_style)
            cfg = page.evaluate("""() => { const r = window.__speech.last;
                return r ? { lang: r.lang, interim: r.interimResults, cont: r.continuous, alt: r.maxAlternatives,
                             started: window.__speech.started, n: window.__speech.instances.length } : null; }""")
            check(cfg and cfg["lang"] == "ko-KR" and cfg["interim"] is True and cfg["cont"] is False
                  and cfg["alt"] == 1, "SpeechRecognition 설정 ko-KR/interim/continuous/maxAlternatives", cfg)
            check(cfg and cfg["started"] == 1 and cfg["n"] == 1, "마이크 탭 1번 = 인식 시작 1번", cfg)

            # onstart 도착 → 빨간 펄스 + '듣는 중…'
            page.evaluate("() => window.__speechEmit('onstart')")
            page.wait_for_timeout(80)
            live = page.evaluate("""() => {
                const btn = document.querySelector('#micBtn'), msg = document.querySelector('#micMsg');
                const cs = getComputedStyle(btn);
                return { opening: btn.classList.contains('opening'), listening: btn.classList.contains('listening'),
                         boxOn: btn.closest('.qi-box').classList.contains('listening'),
                         boxOpening: btn.closest('.qi-box').classList.contains('opening'),
                         pressed: btn.getAttribute('aria-pressed'), hidden: msg.hidden,
                         text: window.__micText(), on: msg.classList.contains('on'), wait: msg.classList.contains('wait'),
                         bg: cs.backgroundColor, anim: cs.animationName };
            }""")
            check(live["listening"] and live["boxOn"] and not live["opening"] and not live["boxOpening"]
                  and live["pressed"] == "true", "onstart 후 빨간 펄스 듣는 중 상태", live)
            check((not live["hidden"]) and ("듣는 중… 말해 주세요. 다시 누르면 멈춰요." in live["text"])
                  and live["on"] and not live["wait"], "onstart 후 문구 '듣는 중… 말해 주세요. 다시 누르면 멈춰요.'", live["text"])
            check(live["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") and live["anim"] == "micPulse",
                  "듣는 중 강조색·펄스 애니메이션", (live["bg"], live["anim"]))

            # onspeechstart → '말소리 감지됨…' (짧게)
            page.evaluate("() => window.__speechEmit('onspeechstart')")
            page.wait_for_timeout(80)
            sp = page.evaluate("""() => { const msg = document.querySelector('#micMsg'), btn = document.querySelector('#micBtn');
                return { text: window.__micText(), on: msg.classList.contains('on'), warn: msg.classList.contains('warn'),
                         listening: btn.classList.contains('listening'), anim: getComputedStyle(btn).animationName }; }""")
            check(sp["text"] == "말소리 감지됨…" and sp["on"] and not sp["warn"] and sp["listening"] and sp["anim"] == "micPulse",
                  "onspeechstart → '말소리 감지됨…' 표시", sp)

            # 듣는 중 스크린샷 (interim 텍스트가 보이는 상태) — onresult 후 '듣는 중…' 문구로 복귀
            page.evaluate("() => window.__speechFire('어제 노래방 이천', false)")
            page.wait_for_timeout(140)
            back = page.evaluate("() => window.__micText()")
            check("듣는 중… 말해 주세요" in back, "onresult 후 '듣는 중…' 안내로 복귀", back)
            shots["listening"] = os.path.join(SHOTS, "one-line-budget-v155-listening.png")
            page.screenshot(path=shots["listening"])
            check(os.path.getsize(shots["listening"]) > 10000, "듣는 중 스크린샷 저장", shots["listening"])
            page.evaluate("() => { window.__speech.hold = false; }")

            # ---------- 3) interim → final · 미리보기 · 자동 저장 안 함 ----------
            inter = page.evaluate("""() => ({ val: document.querySelector('#entryInput').value,
                pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                listening: document.querySelector('#micBtn').classList.contains('listening'),
                tx: Object.keys(localStorage).filter(k => k.indexOf('tx:') === 0).length })""")
            check(inter["val"] == "어제 노래방 이천", "interim 텍스트 입력칸 실시간 반영", inter["val"])
            check(inter["listening"], "interim 중에도 듣는 중 유지", inter["listening"])
            check("듣는 중" in inter["pv"], "금액 없는 interim에는 경고 대신 듣는 중 안내", inter["pv"])
            check(inter["tx"] == 0, "interim 중 자동 저장 없음", inter["tx"])

            page.evaluate("() => window.__speechFire('어제 노래방 이천원.', true)")
            page.wait_for_timeout(140)
            page.evaluate("() => window.__speechEnd()")
            page.wait_for_timeout(140)
            fin = page.evaluate("""() => ({ val: document.querySelector('#entryInput').value,
                pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                btn: document.querySelector('#submitBtn').disabled ? 'disabled'
                     : document.querySelector('#submitBtn').innerText.trim(),
                listening: document.querySelector('#micBtn').classList.contains('listening'),
                msgHidden: document.querySelector('#micMsg').hidden,
                tx: Object.keys(localStorage).filter(k => k.indexOf('tx:') === 0).length })""")
            check(fin["val"] == "어제 노래방 이천원", "final: 마침표 제거 후 입력칸 반영", fin["val"])
            check("📅 어제" in fin["pv"] and "여가 · 노래방 · -2,000원" in fin["pv"],
                  "final: 기존 파싱 미리보기 갱신", fin["pv"])
            check(fin["btn"] == "기록하기", "final: 기록하기 버튼 활성화", fin["btn"])
            check(not fin["listening"] and fin["msgHidden"], "final·종료 후 듣는 중 해제 · 안내 숨김", fin)
            check(fin["tx"] == 0, "final 후에도 자동 저장 없음", fin["tx"])

            # ---------- 4) 확인 후 '기록하기' 한 번으로 저장 ----------
            page.click("#submitBtn")
            page.wait_for_timeout(600)
            saved = page.evaluate("""() => { const o = [];
                for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i);
                    if (k.indexOf('tx:') === 0) o.push(JSON.parse(localStorage.getItem(k))); } return o; }""")
            ok = len(saved) == 1 and saved[0].get("name") == "노래방" and saved[0].get("amount") == 2000 \
                and saved[0].get("cat") == "fun" and saved[0].get("type") == "out" and saved[0].get("date") == yesterday
            check(ok, "확인 후 기록하기 한 번으로 저장 (어제 노래방 2,000원 여가)", [(s.get("name"), s.get("amount"), s.get("cat"), s.get("date")) for s in saved])
            check(page.input_value("#entryInput") == "", "저장 후 입력칸 비움", page.input_value("#entryInput"))

            # ---------- 5) 다시 탭해서 중단 ----------
            page.evaluate("() => document.querySelector('#micBtn').click()")
            page.wait_for_timeout(80)
            page.evaluate("() => window.__speechFire('어제 커피 오천원,', false)")
            page.wait_for_timeout(80)
            stop = page.evaluate("""() => {
                const btn = document.querySelector('#micBtn');
                const t0 = performance.now(); btn.click(); const ms = performance.now() - t0;
                const pv = document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim();
                return { ms, listening: btn.classList.contains('listening'), opening: btn.classList.contains('opening'),
                         pressed: btn.getAttribute('aria-pressed'),
                         msgHidden: document.querySelector('#micMsg').hidden,
                         stopped: window.__speech.stopped, n: window.__speech.instances.length,
                         val: document.querySelector('#entryInput').value, pv: pv };
            }""")
            check(not stop["listening"] and not stop["opening"] and stop["pressed"] == "false" and stop["msgHidden"],
                  "다시 탭 즉시 듣는 중 해제", stop)
            check(stop["stopped"] == 1 and stop["n"] == 2, "다시 탭 = rec.stop() 호출 · 새 인식 시작 안 함", stop)
            check(stop["val"] == "어제 커피 오천원", "중단해도 이미 들린 말(interim 만 있어도)은 다듬어 입력칸에 유지", stop["val"])
            check("듣는 중" not in stop["pv"] and "-5,000원" in stop["pv"],
                  "중단 후 미리보기 갱신(듣는 중 안내 아님)", stop["pv"])
            page.evaluate("() => window.__speechEnd()")
            page.wait_for_timeout(100)
            after_stop = page.evaluate("""() => ({ listening: document.querySelector('#micBtn').classList.contains('listening'),
                msgHidden: document.querySelector('#micMsg').hidden })""")
            check(not after_stop["listening"] and after_stop["msgHidden"], "중단 후 onend 와도 조용히 유지", after_stop)
            page.fill("#entryInput", "")
            page.wait_for_timeout(120)

            # ---------- 5b) onstart 없이 onaudiostart 만 와도 듣는 중으로 전환 ----------
            page.evaluate("() => { window.__speech.hold = true; document.querySelector('#micBtn').click(); }")
            page.wait_for_timeout(80)
            pre_audio = page.evaluate("() => window.__micText()")
            check(pre_audio == "마이크 여는 중…", "onaudiostart 전에는 '마이크 여는 중…' 유지", pre_audio)
            page.evaluate("() => window.__speechEmit('onaudiostart')")
            page.wait_for_timeout(80)
            aud = page.evaluate("""() => { const btn = document.querySelector('#micBtn'), msg = document.querySelector('#micMsg');
                return { listening: btn.classList.contains('listening'), opening: btn.classList.contains('opening'),
                         anim: getComputedStyle(btn).animationName, text: window.__micText(), on: msg.classList.contains('on') }; }""")
            check(aud["listening"] and not aud["opening"] and aud["anim"] == "micPulse"
                  and "듣는 중… 말해 주세요" in aud["text"] and aud["on"],
                  "onaudiostart 만 와도 빨간 펄스 + '듣는 중…' 전환", aud)
            page.evaluate("() => { document.querySelector('#micBtn').click(); window.__speech.hold = false; }")
            page.wait_for_timeout(80)
            page.evaluate("() => window.__speechEnd()")
            page.wait_for_timeout(60)
            page.fill("#entryInput", "")
            page.wait_for_timeout(120)

            # ---------- 6) 한국어 수사 · 마침표/쉼표 제거 (음성 결과 그대로) ----------
            NUM_CASES = [
                ("이천원.", "이천원", "-2,000원"),
                ("오천 원,", "오천 원", "-5,000원"),
                ("만 오천원.", "만 오천원", "-15,000원"),
                ("일만 이천원.", "일만 이천원", "-12,000원"),
                ("삼천오백원.", "삼천오백원", "-3,500원"),
                ("만 오천 원", "만 오천 원", "-15,000원"),
                ("일만 이천 원.", "일만 이천 원", "-12,000원"),
                ("삼천 오백원!", "삼천 오백원", "-3,500원"),
                ("저번주 일요일 노래방 이천원.", "저번주 일요일 노래방 이천원", "-2,000원"),
                ("오천 원이요.", "오천 원", "-5,000원"),
            ]
            for say, want_val, want_amt in NUM_CASES:
                page.evaluate("() => document.querySelector('#micBtn').click()")
                page.wait_for_timeout(40)
                page.evaluate("(t) => window.__speechFire(t, true)", say)
                page.wait_for_timeout(90)
                page.evaluate("() => window.__speechEnd()")
                page.wait_for_timeout(90)
                snap = page.evaluate("""() => ({ val: document.querySelector('#entryInput').value,
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim() })""")
                check(snap["val"] == want_val and want_amt in snap["pv"]
                      and "2건" not in snap["pv"],
                      "음성 보정 %r → %r %s" % (say, want_val, want_amt), snap)
                if "저번주 일요일" in say:
                    want_day = (today + timedelta(days=-7 + (6 - today.weekday()))).isoformat()
                    y, m, d = (int(x) for x in want_day.split("-"))
                    check(("📅 %d월 %d일" % (m, d)) in snap["pv"] and "여가 · 노래방" in snap["pv"],
                          "음성 '저번주 일요일 노래방 이천원' 날짜·항목·분류", snap["pv"])
                page.fill("#entryInput", "")
                page.wait_for_timeout(60)

            # ---------- 7) 오류 안내: 권한 거부 · no-speech · audio-capture · network ----------
            def err_flow(code, wants, label):
                page.evaluate("() => document.querySelector('#micBtn').click()")
                page.wait_for_timeout(50)
                during = page.evaluate("() => document.querySelector('#micBtn').classList.contains('listening')")
                page.evaluate("(c) => window.__speechError(c)", code)
                page.wait_for_timeout(110)
                snap = page.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                    return { hidden: m.hidden, text: m.innerText.trim(), warn: m.classList.contains('warn'),
                             listening: b.classList.contains('listening'), pressed: b.getAttribute('aria-pressed'),
                             overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth }; }""")
                check(during, "%s: 누르는 즉시 듣는 중" % label, during)
                check((not snap["hidden"]) and snap["warn"] and all(w in snap["text"] for w in wants),
                      "%s 안내 문구" % label, snap["text"])
                check(not snap["listening"] and snap["pressed"] == "false", "%s: 듣는 중 해제" % label, snap)
                check(snap["overflow"] <= 0, "%s: 안내 줄 가로 넘침 0" % label, snap["overflow"])
                return snap

            err_flow("not-allowed", ["마이크 권한", "Safari", "키보드 마이크"], "권한 거부")
            err_flow("service-not-allowed", ["마이크 권한", "Safari"], "service-not-allowed")
            err_flow("no-speech", ["소리가 안 들렸어요"], "no-speech")
            err_flow("audio-capture", ["마이크를 찾지 못했어요"], "audio-capture")
            err_flow("network", ["연결하지 못했어요", "인터넷"], "network")

            # 오류 뒤 다시 누르면 경고가 지워지고 듣는 중으로
            page.evaluate("() => document.querySelector('#micBtn').click()")
            page.wait_for_timeout(80)
            retry = page.evaluate("""() => { const m = document.querySelector('#micMsg');
                return { listening: document.querySelector('#micBtn').classList.contains('listening'),
                         text: m.innerText.trim(), warn: m.classList.contains('warn'), hidden: m.hidden }; }""")
            check(retry["listening"] and (not retry["hidden"]) and (not retry["warn"]) and "듣는 중" in retry["text"],
                  "오류 뒤 다시 누르면 경고 지우고 다시 듣기", retry)
            page.evaluate("() => window.__speechError('no-speech')")
            page.wait_for_timeout(80)

            # ---------- 8) 다크 테마 듣는 중 스크린샷·가시성 ----------
            page.evaluate("() => { localStorage.setItem('theme', 'dark'); }")
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            page.evaluate("() => document.querySelector('#micBtn').click()")
            page.wait_for_timeout(80)
            page.evaluate("() => window.__speechFire('어제 노래방 이천', false)")
            page.wait_for_timeout(120)
            dark = page.evaluate("""() => { const b = document.querySelector('#micBtn'), m = document.querySelector('#micMsg'),
                cs = getComputedStyle(b), ms = getComputedStyle(m);
                return { dark: document.documentElement.getAttribute('data-theme'), color: cs.color, bg: cs.backgroundColor,
                         msgColor: ms.color, msgBg: ms.backgroundColor,
                         overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth }; }""")
            check(dark["dark"] == "dark" and dark["bg"] not in ("rgba(0, 0, 0, 0)", "transparent")
                  and dark["overflow"] <= 0, "다크 테마 듣는 중 강조색 · 가로 넘침 0", dark)
            shots["dark"] = os.path.join(SHOTS, "one-line-budget-v155-dark-listening.png")
            page.screenshot(path=shots["dark"])
            check(os.path.getsize(shots["dark"]) > 10000, "다크 듣는 중 스크린샷 저장", shots["dark"])
            page.evaluate("() => window.__speechEnd()")

            # ---------- 8b) 워치독: onstart 4초 미발생 → abort + '시작 응답 없음' ----------
            ctx3, page3 = new_page(MOCK_SR)
            page3.goto(url, wait_until="load")
            page3.wait_for_timeout(700)
            page3.evaluate("() => { window.__speech.hold = true; document.querySelector('#micBtn').click(); }")
            page3.wait_for_timeout(600)
            p3_pre = page3.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { text: window.__micText(), opening: b.classList.contains('opening'), listening: b.classList.contains('listening'),
                         aborted: window.__speech.aborted }; }""")
            check(p3_pre["opening"] and not p3_pre["listening"] and p3_pre["text"] == "마이크 여는 중…"
                  and p3_pre["aborted"] == 0, "onstart 전(0.6초)에는 아직 '여는 중' 유지", p3_pre)
            page3.wait_for_timeout(2700)   # 탭 후 약 3.4초 — v1.5.4 라면 이미 끊겼을 시점, 이제는 아직 '여는 중'
            p3_mid = page3.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { hidden: m.hidden, text: window.__micText(), opening: b.classList.contains('opening'),
                         listening: b.classList.contains('listening'), aborted: window.__speech.aborted }; }""")
            check((not p3_mid["hidden"]) and p3_mid["opening"] and not p3_mid["listening"]
                  and p3_mid["text"] == "마이크 여는 중…" and p3_mid["aborted"] == 0,
                  "onstart 전 3.4초 시점에도 '여는 중' 유지 (3초 → 4초 여유)", p3_mid)
            page3.wait_for_timeout(900)    # 탭 후 약 4.3초
            p3 = page3.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { hidden: m.hidden, text: window.__micText(), warn: m.classList.contains('warn'),
                         opening: b.classList.contains('opening'), listening: b.classList.contains('listening'),
                         pressed: b.getAttribute('aria-pressed'), aborted: window.__speech.aborted,
                         active: document.activeElement ? document.activeElement.id : '',
                         overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth }; }""")
            check((not p3["hidden"]) and p3["warn"] and "이 화면에서는 마이크가 열리지 않아요" in p3["text"]
                  and "Safari" in p3["text"] and "키보드 마이크(🎙️)" in p3["text"] and "(시작 응답 없음)" in p3["text"],
                  "onstart 4초 미발생 → 시작 응답 없음 안내", p3["text"])
            check(p3["aborted"] == 1 and not p3["listening"] and not p3["opening"] and p3["pressed"] == "false",
                  "onstart 4초 미발생 → abort 후 대기 상태 해제", p3)
            check(p3["active"] != "entryInput", "실패 안내 중 키보드 강제 팝업(입력칸 포커스) 없음", p3["active"])
            check(p3["overflow"] <= 0, "시작 응답 없음 안내 줄 가로 넘침 0", p3["overflow"])
            # 늦게 onstart 가 와도 이미 끝난 세션이라 무시하고 안내를 유지한다
            page3.evaluate("() => window.__speechEmit('onstart')")
            page3.wait_for_timeout(400)
            p3_after = page3.evaluate("""() => ({ text: window.__micText(),
                aborted: window.__speech.aborted, listening: document.querySelector('#micBtn').classList.contains('listening'),
                opening: document.querySelector('#micBtn').classList.contains('opening') })""")
            check(p3_after["text"] == p3["text"] and p3_after["aborted"] == 1
                  and not p3_after["listening"] and not p3_after["opening"],
                  "시작 응답 없음 뒤 늦은 onstart 무시 · 중복 abort 없음", p3_after)
            ctx3.close()

            # ---------- 8c) 워치독 v1.5.5: 6초 경과 유지·7초 onresult 반영 / 11초 타임아웃 → stop()+flush 1.8초 → 그래도 없으면 abort ----------
            ctx4, page4 = new_page(MOCK_SR)
            page4.goto(url, wait_until="load")
            page4.wait_for_timeout(700)

            # (1) onstart 후 6초가 지나도 끊기지 않고 유지되다가 7초에 온 onresult 가 정상 반영된다
            page4.evaluate("() => document.querySelector('#micBtn').click()")   # onstart 동기 도착
            page4.wait_for_timeout(300)
            p4_live = page4.evaluate("""() => ({ listening: document.querySelector('#micBtn').classList.contains('listening'),
                text: window.__micText() }) """)
            check(p4_live["listening"] and "듣는 중… 말해 주세요" in p4_live["text"], "워치독 시작: onstart 후 듣는 중", p4_live)
            page4.wait_for_timeout(6000)   # onstart 후 약 6.3초 — v1.5.4 라면 6초에 abort 하던 시점
            p4_6 = page4.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { text: window.__micText(), warn: m.classList.contains('warn'), hidden: m.hidden,
                         listening: b.classList.contains('listening'),
                         aborted: window.__speech.aborted, stopped: window.__speech.stopped }; }""")
            check(p4_6["listening"] and (not p4_6["hidden"]) and not p4_6["warn"]
                  and p4_6["aborted"] == 0 and p4_6["stopped"] == 0
                  and "소리 입력 없음" not in p4_6["text"] and "듣는 중… 말해 주세요" in p4_6["text"],
                  "6초 경과에도 끊기지 않고 '듣는 중' 유지 (v1.5.4 의 6초 abort 제거)", p4_6)
            page4.wait_for_timeout(700)    # onstart 후 약 7.0초
            page4.evaluate("() => window.__speechFire('어제 커피 오천원.', true)")
            page4.wait_for_timeout(150)
            p4_7 = page4.evaluate("""() => ({ val: document.querySelector('#entryInput').value,
                pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                listening: document.querySelector('#micBtn').classList.contains('listening'),
                aborted: window.__speech.aborted, stopped: window.__speech.stopped,
                text: window.__micText() }) """)
            check(p4_7["val"] == "어제 커피 오천원" and "듣는 중… 말해 주세요" in p4_7["text"]
                  and p4_7["listening"] and p4_7["aborted"] == 0 and p4_7["stopped"] == 0,
                  "7초에 도착한 onresult 정상 반영 (끊김 없음)", p4_7)
            page4.evaluate("() => window.__speechEnd()")
            page4.wait_for_timeout(120)
            page4.fill("#entryInput", "")
            page4.wait_for_timeout(100)

            # (2) onstart 후 11초 무응답: 즉시 abort 금지 → rec.stop() 먼저, 1.8초 flush 뒤에도 결과 없으면 abort + 경고
            page4.evaluate("() => document.querySelector('#micBtn').click()")
            page4.wait_for_timeout(10300)   # onstart 후 약 10.4초 — 아직 살아 있어야
            p4_pre11 = page4.evaluate("""() => ({ listening: document.querySelector('#micBtn').classList.contains('listening'),
                text: window.__micText(), aborted: window.__speech.aborted, stopped: window.__speech.stopped }) """)
            check(p4_pre11["listening"] and p4_pre11["aborted"] == 0 and p4_pre11["stopped"] == 0,
                  "11초 전(약 10.4초)에는 아직 듣는 중 유지", p4_pre11)
            page4.wait_for_timeout(900)    # onstart 후 약 11.3초 — tSpeech 만료 → stop() 시작, abort 는 아직 0
            p4_fl1 = page4.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { text: window.__micText(), warn: m.classList.contains('warn'), hidden: m.hidden,
                         listening: b.classList.contains('listening'),
                         aborted: window.__speech.aborted, stopped: window.__speech.stopped }; }""")
            check(p4_fl1["stopped"] == 1 and p4_fl1["aborted"] == 0 and p4_fl1["listening"] and not p4_fl1["warn"],
                  "11초 무응답: 즉시 abort 대신 먼저 rec.stop() 호출 · flush 대기", p4_fl1)
            page4.wait_for_timeout(2000)   # onstart 후 약 13.3초 (flush 는 12.8초에 끝남)
            p4a = page4.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { text: window.__micText(), warn: m.classList.contains('warn'), hidden: m.hidden,
                         listening: b.classList.contains('listening'), pressed: b.getAttribute('aria-pressed'),
                         aborted: window.__speech.aborted, stopped: window.__speech.stopped,
                         overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth }; }""")
            check((not p4a["hidden"]) and p4a["warn"] and "소리 입력 없음" in p4a["text"]
                  and "권한" in p4a["text"] and "Safari" in p4a["text"] and "키보드 마이크" in p4a["text"],
                  "flush 1.8초에도 결과 없음 → '소리 입력 없음' 경고", p4a["text"])
            check(p4a["aborted"] == 1 and p4a["stopped"] == 1 and not p4a["listening"] and p4a["pressed"] == "false",
                  "진짜 무응답일 때만 abort 후 듣는 중 해제", p4a)
            check(p4a["overflow"] <= 0, "소리 입력 없음 안내 줄 가로 넘침 0", p4a["overflow"])

            # (3) flush(1.8초) 대기 중 final onresult 가 오면 살리고 그 자리에서 조용히 마무리
            page4.evaluate("() => document.querySelector('#micBtn').click()")
            page4.wait_for_timeout(11200)   # tSpeech(11초) 만료 → stop() → flush 대기 중
            page4.evaluate("() => window.__speechFire('어제 노래방 이천원.', true)")
            page4.wait_for_timeout(150)
            p4_fin = page4.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { val: document.querySelector('#entryInput').value,
                         pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                         listening: b.classList.contains('listening'), hidden: m.hidden, warn: m.classList.contains('warn'),
                         aborted: window.__speech.aborted, stopped: window.__speech.stopped }; }""")
            check(p4_fin["val"] == "어제 노래방 이천원" and "-2,000원" in p4_fin["pv"],
                  "타임아웃 flush 중 도착한 final onresult 살림 (입력칸·미리보기 반영)", p4_fin)
            check(p4_fin["stopped"] == 2 and p4_fin["aborted"] == 1 and not p4_fin["listening"]
                  and p4_fin["hidden"] and not p4_fin["warn"],
                  "flush 중 결과 확보 → abort·경고 없이 조용히 정리", p4_fin)
            page4.fill("#entryInput", "")
            page4.wait_for_timeout(100)

            # (4) flush 대기 중 interim 만 와도 입력칸에 남기고 flush 끝에 깔끔히 정리 (경고 없음)
            page4.evaluate("() => document.querySelector('#micBtn').click()")
            page4.wait_for_timeout(11200)
            page4.evaluate("() => window.__speechFire('어제 커피 오천', false)")
            page4.wait_for_timeout(150)
            p4_it1 = page4.evaluate("""() => ({ val: document.querySelector('#entryInput').value,
                listening: document.querySelector('#micBtn').classList.contains('listening'),
                aborted: window.__speech.aborted, stopped: window.__speech.stopped }) """)
            check(p4_it1["val"] == "어제 커피 오천" and p4_it1["stopped"] == 3 and p4_it1["aborted"] == 1,
                  "flush 중 interim 도착 → 입력칸에 반영 · abort 없음", p4_it1)
            page4.wait_for_timeout(2100)   # flush 종료(11 + 1.8 = 12.8초) 뒤
            p4_it2 = page4.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { val: document.querySelector('#entryInput').value, listening: b.classList.contains('listening'),
                         hidden: m.hidden, warn: m.classList.contains('warn'), text: window.__micText(),
                         aborted: window.__speech.aborted, stopped: window.__speech.stopped }; }""")
            check(p4_it2["val"] == "어제 커피 오천" and not p4_it2["listening"] and p4_it2["hidden"]
                  and not p4_it2["warn"] and p4_it2["aborted"] == 1 and p4_it2["stopped"] == 3,
                  "flush 끝: interim 만 있어도 입력칸 유지 · 경고 없이 정리(abort 없음)", p4_it2)
            page4.fill("#entryInput", "")
            page4.wait_for_timeout(100)

            # (5) speechstart 가 오면 11초 tSpeech 워치독 해제 → 12초 onresult 워치독 → stop()+flush → 경고
            page4.evaluate("() => document.querySelector('#micBtn').click()")
            page4.wait_for_timeout(300)
            page4.evaluate("() => window.__speechEmit('onspeechstart')")
            page4.wait_for_timeout(120)
            p4b_mid = page4.evaluate("""() => ({ text: window.__micText(),
                listening: document.querySelector('#micBtn').classList.contains('listening'), aborted: window.__speech.aborted }) """)
            check(p4b_mid["listening"] and p4b_mid["text"] == "말소리 감지됨…" and p4b_mid["aborted"] == 1,
                  "speechstart 후 '말소리 감지됨…' 표시", p4b_mid)
            page4.wait_for_timeout(11000)   # onstart 후 약 11.4초 — speechstart 덕분에 아직 살아 있음 (tResult 12초 전)
            p4b_11 = page4.evaluate("""() => ({ listening: document.querySelector('#micBtn').classList.contains('listening'),
                text: window.__micText(), aborted: window.__speech.aborted, stopped: window.__speech.stopped }) """)
            check(p4b_11["listening"] and p4b_11["aborted"] == 1 and p4b_11["stopped"] == 3
                  and "소리 입력 없음" not in p4b_11["text"] and "말소리 감지됨" in p4b_11["text"],
                  "speechstart 가 오면 11초 tSpeech 워치독 해제(11초 시점에도 듣는 중 유지)", p4b_11)
            page4.wait_for_timeout(900)    # onstart 후 약 12.3초 — tResult 만료 → stop() 시작, abort 는 아직
            p4b_fl = page4.evaluate("""() => ({ listening: document.querySelector('#micBtn').classList.contains('listening'),
                aborted: window.__speech.aborted, stopped: window.__speech.stopped }) """)
            check(p4b_fl["stopped"] == 4 and p4b_fl["aborted"] == 1 and p4b_fl["listening"],
                  "speechstart 후 12초 onresult 없음 → 먼저 stop() · flush 대기", p4b_fl)
            page4.wait_for_timeout(1900)   # onstart 후 약 14.2초 (flush 는 13.8초에 끝남)
            p4b_9 = page4.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { text: window.__micText(), warn: m.classList.contains('warn'), hidden: m.hidden,
                         listening: b.classList.contains('listening'), pressed: b.getAttribute('aria-pressed'),
                         aborted: window.__speech.aborted, stopped: window.__speech.stopped }; }""")
            check((not p4b_9["hidden"]) and p4b_9["warn"] and "소리 입력 없음" in p4b_9["text"],
                  "speechstart 후 12초 onresult 없음 + flush 1.8초에도 없음 → '소리 입력 없음' 경고", p4b_9["text"])
            check(p4b_9["aborted"] == 2 and p4b_9["stopped"] == 4 and not p4b_9["listening"] and p4b_9["pressed"] == "false",
                  "12초 무응답 → flush 뒤 abort + 듣는 중 해제", p4b_9)

            # (6) 연속 사용: 이전 세션이 아직 살아 있을 때 새로 누르면 abort 로 정리 후 새 인스턴스 시작
            page4.evaluate("() => document.querySelector('#micBtn').click()")
            page4.wait_for_timeout(200)
            page4.evaluate("() => window.__speechFire('어제 커피 오천', false)")
            page4.wait_for_timeout(80)
            page4.evaluate("() => document.querySelector('#micBtn').click()")   # 수동 중단 → stop() (onend 는 아직 안 옴)
            page4.wait_for_timeout(80)
            p4_seq1 = page4.evaluate("""() => ({ stopped: window.__speech.stopped, aborted: window.__speech.aborted,
                n: window.__speech.instances.length, listening: document.querySelector('#micBtn').classList.contains('listening') }) """)
            page4.evaluate("() => document.querySelector('#micBtn').click()")   # 이전 rec 가 살아 있는 채로 새 시작
            page4.wait_for_timeout(200)
            p4_seq2 = page4.evaluate("""() => ({ stopped: window.__speech.stopped, aborted: window.__speech.aborted,
                n: window.__speech.instances.length, listening: document.querySelector('#micBtn').classList.contains('listening'),
                text: window.__micText(), started: window.__speech.started }) """)
            check(p4_seq1["stopped"] == 5 and p4_seq1["aborted"] == 2 and not p4_seq1["listening"],
                  "연속 사용 준비: 수동 중단 = stop() 1회", p4_seq1)
            check(p4_seq2["n"] == p4_seq1["n"] + 1 and p4_seq2["aborted"] == p4_seq1["aborted"] + 1
                  and p4_seq2["listening"] and "듣는 중… 말해 주세요" in p4_seq2["text"],
                  "이전 세션이 살아 있으면 abort 로 정리하고 새 인스턴스 시작", p4_seq2)
            page4.evaluate("() => document.querySelector('#micBtn').click()")  # 수동 중단
            page4.wait_for_timeout(80)
            page4.evaluate("() => window.__speechEnd()")
            ctx4.close()

            # ---------- 9) 미지원 브라우저 폴백 ----------
            ctx2, page2 = new_page(NO_SR)
            page2.goto(url, wait_until="load")
            page2.wait_for_timeout(700)
            has = page2.evaluate("() => !!(window.SpeechRecognition || window.webkitSpeechRecognition)")
            page2.evaluate("() => document.querySelector('#micBtn').click()")
            page2.wait_for_timeout(120)
            fb = page2.evaluate("""() => { const m = document.querySelector('#micMsg'), b = document.querySelector('#micBtn');
                return { hidden: m.hidden, text: m.innerText.trim(), warn: m.classList.contains('warn'),
                         listening: b.classList.contains('listening'), w: b.getBoundingClientRect().width,
                         overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                         pv: document.querySelector('#preview').innerText.trim() }; }""")
            check(not has, "미지원 컨텍스트에 SpeechRecognition 없음", has)
            check((not fb["hidden"]) and fb["warn"] and "지원하지 않아요" in fb["text"],
                  "미지원 브라우저 안내 표시", fb["text"])
            check(not fb["listening"] and fb["w"] >= 44 and fb["overflow"] <= 0, "미지원 환경에서 버튼·레이아웃 정상", fb)
            # 미지원 상태에서 버튼을 여러 번 눌러도 예외 없음
            page2.evaluate("() => { const b = document.querySelector('#micBtn'); b.click(); b.click(); }")
            page2.wait_for_timeout(100)
            ctx2.close()

            ctx.close()
            b.close()
    finally:
        srv.terminate()

    check(not errs, "콘솔·페이지 에러 0", errs)
    check(not supabase, "Supabase 요청 0", supabase)
    fails = [r for r in results if not r[0]]
    print("\n==== v1.5.5 음성 입력 QA: %d/%d PASS, %d FAIL ====" % (len(results) - len(fails), len(results), len(fails)))
    for ok, name, detail in results:
        print(("PASS " if ok else "FAIL ") + name + (("  :: " + str(detail)) if (not ok or "스크린샷" in name) else ""))
    print("SHOTS:", json.dumps(shots, ensure_ascii=False))
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
