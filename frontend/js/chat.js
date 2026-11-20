// UI-01 대화 화면 앱 (화면설계서 5 · 6 · 7 · 8절)
const { createApp, ref, reactive, computed, watch, nextTick, onMounted } = Vue;

const SS_SESSION = 'jwp.session_id';
const SS_LOCATION = 'jwp.location';

function ssGet(k) { try { return sessionStorage.getItem(k); } catch (e) { return null; } }
function ssSet(k, v) { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v); } catch (e) { /* 무시 */ } }

// 실행 과정 줄 만들기 (7-2 · 7-3): step.enter 는 숨기고, tool.result 는 앞 tool.call 줄 끝에 붙입니다
function buildTrace(trace, replanPoints) {
  const lines = [];
  const rp = new Set(replanPoints || []);
  let replanned = false;
  let lastCall = null;
  (trace || []).slice().sort((a, b) => a.seq - b.seq).forEach((ev) => {
    const p = ev.payload || {};
    switch (ev.event) {
      case 'session.start':
        lines.push({ seq: ev.seq, label: p.follow_up ? '이어서' : '요청 시작',
          det: `${p.has_location ? '위치 있음' : '위치 없음'} · ${p.follow_up ? '이어지는 대화' : '새 대화'}`, res: '', cls: '' });
        break;
      case 'step.exit':
        lines.push({ seq: ev.seq, label: `● ${STEP_NAMES[p.step] || p.step}`, det: '',
          res: p.ok === false ? '✗' : (p.duration_ms != null ? `${p.duration_ms}ms` : ''), resBad: p.ok === false, cls: p.ok === false ? 'err' : '' });
        break;
      case 'tool.call': {
        const args = p.args || {};
        const vals = Object.values(args).filter((v) => v !== null && v !== '' && (typeof v === 'string' || typeof v === 'number')).map(String);
        const summary = vals.join(' · ');
        lastCall = reactive({ seq: ev.seq, label: `└ ${TOOL_NAMES[p.tool] || p.tool}`,
          det: summary.length > 40 ? summary.slice(0, 40) + '…' : (summary || '인자'),
          args: JSON.stringify(args, null, 1), showArgs: false, res: '…', resBad: false, cls: replanned ? 'i2' : 'i1' });
        lines.push(lastCall);
        break;
      }
      case 'tool.result':
        if (lastCall) {
          lastCall.res = p.ok ? `✓ ${p.duration_ms != null ? p.duration_ms + ' ms' : ''}`.trim() : `✗ ${p.error_code || '실패'}`;
          lastCall.resBad = !p.ok;
          lastCall = null;
        }
        break;
      case 'decision':
        lines.push({ seq: ev.seq, label: `◇ 판단: ${DECISION_NAMES[p.kind] || p.kind}`, det: p.reason ? `— ${p.reason}` : '', res: '', cls: '' });
        break;
      case 'replan':
        replanned = true;
        lines.push({ seq: ev.seq, label: `◆ 재계획 ${p.count}회 — ${STRATEGY_NAMES[p.strategy] || p.strategy || '전략 없음'}`,
          det: p.reason ? `: ${p.reason}` : '', res: '', cls: 'replan' + (rp.has(ev.seq) ? '' : '') });
        break;
      case 'session.end':
        lines.push({ seq: ev.seq, label: '종료', det: `(${p.stop_reason || 'done'})`, res: '', cls: '' });
        break;
      default:
        break;   // step.enter 등은 표시하지 않음
    }
  });
  return lines;
}

const app = createApp({
  setup() {
    const { alerts, push, close: closeAlert, clear: clearAlerts } = useAlerts();
    const params = new URLSearchParams(location.search);
    const nowParam = params.get('now');   // 시연용 기준 시각 (6-3 주)

    // ── 위치 상태 (6-1 · 6-2 · 6-6) ──────────────────────────────────
    const loc = reactive({ mode: 'none', lat: null, lng: null, city: '', area: '' });
    const gpsGuess = reactive({ city: '', area: '' });
    const picking = ref(false);
    const pickError = ref('');
    const dragging = ref(false);
    const locAttn = ref(false);
    const locHint = ref('');
    const mapFolded = ref(false);
    const mapEl = ref(null);
    const mapState = ref('loading');
    const pickCirclePx = ref(320);
    let mapInst = null;

    const cityOptions = CITIES.map((c) => c.city);
    const cityShown = computed(() => (loc.mode === 'area' ? loc.city : loc.mode === 'gps' ? gpsGuess.city : ''));
    const areaShown = computed(() => (loc.mode === 'area' ? loc.area : loc.mode === 'gps' ? gpsGuess.area : ''));
    const areaOptions = computed(() => {
      const c = CITIES.find((x) => x.city === cityShown.value);
      return c ? c.areas.map((a) => a.name) : [];
    });
    const locLabel = computed(() => {
      if (loc.mode === 'gps') {
        return gpsGuess.city
          ? `현재 위치 사용 중 · ${gpsGuess.city} ${gpsGuess.area || ''} 부근`.replace(/\s+부근$/, ' 부근')
          : `현재 위치 사용 중 (${loc.lat.toFixed(2)}, ${loc.lng.toFixed(2)})`;
      }
      if (loc.mode === 'area') return `지역: ${loc.city} · ${loc.area}`;
      if (loc.mode === 'map') return '지도에서 선택 (반경 1km)';
      return '위치 미설정';
    });

    function saveLoc() {
      ssSet(SS_LOCATION, loc.mode === 'none' ? null : JSON.stringify({ ...loc }));
    }
    function applyLoc(next, { pan = true } = {}) {
      Object.assign(loc, { lat: null, lng: null, city: '', area: '' }, next);
      locHint.value = '';
      saveLoc();
      if (mapInst) mapInst.setLocation(loc, { pan });
    }

    function useGps(silent) {
      picking.value = false;
      if (!navigator.geolocation) {
        if (!silent) push('warning', '현재 위치를 확인하지 못했습니다. 지역을 선택해 주세요.');
        return;
      }
      navigator.geolocation.getCurrentPosition((pos) => {
        const { latitude: lat, longitude: lng } = pos.coords;
        Object.assign(gpsGuess, nearestArea(lat, lng));
        applyLoc({ mode: 'gps', lat, lng });
      }, (err) => {
        if (silent) return;
        push('warning', err && err.code === 1
          ? '위치 권한이 없어 현재 위치를 쓸 수 없습니다. 지역을 선택해 주세요.'
          : '현재 위치를 확인하지 못했습니다. 지역을 선택해 주세요.');
        locHint.value = '현재 위치를 쓸 수 없어요. 도시를 골라 주세요';
      }, { timeout: 10000, maximumAge: 60000 });
    }

    function pickCity(city) {
      const c = CITIES.find((x) => x.city === city);
      if (!c) return;
      const a = c.areas[0];
      picking.value = false;
      applyLoc({ mode: 'area', city, area: a.name, lat: a.lat, lng: a.lng });
    }
    function pickArea(area) {
      const a = findArea(cityShown.value, area);
      if (!a) return;
      picking.value = false;
      applyLoc({ mode: 'area', city: cityShown.value, area, lat: a.lat, lng: a.lng });
    }

    function startPick() {
      if (!mapInst) return;
      pickError.value = '';
      picking.value = true;
      updatePickCircle();
      if (mapInst.map.getZoom() < 13) mapInst.map.setZoom(14);
    }
    function cancelPick() { picking.value = false; pickError.value = ''; }
    function confirmPick() {
      const c = mapInst.center();
      if (!inJapan(c.lat, c.lng)) { pickError.value = '일본 안에서 골라 주세요'; return; }
      picking.value = false;
      applyLoc({ mode: 'map', lat: c.lat, lng: c.lng }, { pan: false });
    }
    // 고르는 중의 점선 원을 실제 1km 크기로 (지도 축척에 맞춤)
    function updatePickCircle() {
      if (!mapInst) return;
      const m = mapInst.map;
      const lat = m.getCenter().lat();
      const mpp = 156543.03392 * Math.cos(lat * Math.PI / 180) / Math.pow(2, m.getZoom());
      pickCirclePx.value = Math.max(40, Math.min(2000, Math.round(2000 / mpp)));
    }
    function recenter() {
      if (mapInst && loc.mode !== 'none' && loc.lat != null) mapInst.panTo({ lat: loc.lat, lng: loc.lng }, 14);
    }

    // ── 대화 상태 ───────────────────────────────────────────────────
    const sessionId = ref(ssGet(SS_SESSION));
    const draft = ref('');
    const turns = ref([]);
    const busy = ref(false);
    const panelOpen = ref(false);   // 실행 과정 패널은 화면 크기와 상관없이 접힌 채 시작 (머리의 ▸ 펼치기로 엶)
    const openBundles = reactive(new Set());
    const highlight = reactive({ turnId: null, seq: null });
    const convEl = ref(null);
    const inputEl = ref(null);
    let turnSeq = 0;

    // 예시 문장의 복귀 시각: 지금(일본 시각, 시연용 ?now= 가 있으면 그 시각)에서 3시간 뒤를 가까운 정시로.
    // 늦은 밤이면 23시를 넘지 않게 합니다 (자정을 넘는 코스는 계획으로 저장할 수 없음)
    function exampleReturnHour() {
      let base = nowParam ? new Date(nowParam) : new Date();
      if (Number.isNaN(base.getTime())) base = new Date();
      const later = new Date(base.getTime() + 3 * 3600 * 1000 + 30 * 60 * 1000);   // +3시간, 30분은 반올림용
      const h = Number(new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Tokyo', hour: 'numeric', hourCycle: 'h23' }).format(later));
      const nowH = Number(new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Tokyo', hour: 'numeric', hourCycle: 'h23' }).format(base));
      return h < nowH ? 23 : Math.min(h, 23);   // 날짜가 넘어가면(밤 9시 이후) 23시
    }
    const examples = [`난바, ${exampleReturnHour()}시까지 난바역으로 돌아와야 해. 걸어서 2~3곳 돌 코스 짜 줘`, '사용법 알려줘'];
    const turnsDesc = computed(() => turns.value.slice().reverse());
    const panelHead = computed(() => {
      const last = turns.value[turns.value.length - 1];
      if (!last) return '아직 요청 없음';
      if (last.state === 'loading') return `요청 #${last.n} · 처리 중`;
      return `요청 #${last.n} · 재계획 ${replanCount(last)}회`;
    });

    function fillExample(ex) { draft.value = ex; nextTick(() => inputEl.value && inputEl.value.focus()); }
    function onEnter(e) {
      if (e.shiftKey || e.isComposing || e.keyCode === 229) return;
      e.preventDefault();
      send();
    }

    async function send(text) {
      let message = (text != null ? text : draft.value).trim();
      if (!message || busy.value) return;
      if (message.length > 500) { push('warning', '요청은 500자 이하로 적어 주세요.'); return; }
      // 드롭다운으로 지역을 골랐어도, 문장에서 지역(12곳 중 하나)을 직접 말했으면 문장의 지역을 따르고 아무것도 붙이지 않습니다.
      // 문장에 지역이 없을 때만 고른 지역을 앞에 붙여 보냅니다 (6-2). "난바역으로 돌아와"의 '난바역'은 복귀 지점이라 지역으로 보지 않음
      if (text == null && loc.mode === 'area' && loc.area && !mentionedArea(message)) message = `${loc.area}, ${message}`;
      const body = { message };
      if (sessionId.value) body.session_id = sessionId.value;
      if ((loc.mode === 'gps' || loc.mode === 'map') && loc.lat != null) body.location = { lat: loc.lat, lng: loc.lng };
      if (nowParam) body.now = nowParam;

      const turn = reactive({ id: ++turnSeq, n: turns.value.length + 1, message, state: 'loading', res: null, lines: [],
        started: performance.now(), ms: null, saved: false, exclOpen: false, rawOpen: false, errorText: '' });
      turns.value.push(turn);
      busy.value = true;
      if (text == null) draft.value = '';
      // 이전 요청의 안내는 지웁니다. 설정 문제가 그대로면 이번 응답에서 다시 뜹니다 (setup 배너는 시간으로는 닫히지 않음)
      clearAlerts('warning'); clearAlerts('error'); clearAlerts('setup');
      scrollConv('bottom');

      const r = await Api.chat(body);
      turn.ms = performance.now() - turn.started;
      busy.value = false;
      if (!r.ok) {
        turn.state = 'failed';
        turn.errorText = r.error.message;
        push('error', r.error.message, r.error.kind === 'network' ? { action: { label: '다시 시도', retry: turn.message } } : {});
        openOnly(turn);
        return;
      }
      const res = r.data;
      turn.res = res;
      turn.state = 'done';
      turn.exclOpen = res.status === 'infeasible';
      turn.lines = buildTrace(res.trace, res.replan_points);
      if (res.session_id) { sessionId.value = res.session_id; ssSet(SS_SESSION, res.session_id); }
      openOnly(turn);
      handleStatus(turn);
      if (res.course && res.status === 'ok') {
        highlight.turnId = turn.id; highlight.seq = null;
        if (mapInst) mapInst.setCourse(res.course);
      }
      await nextTick();
      scrollConv(turn.id);
      if (res.status === 'clarify') focusInput();
    }

    function handleStatus(turn) {
      const s = turn.res.status;
      if (s === 'rate_limited') push('warning', '호출 한도에 닿았습니다. 잠시 뒤 다시 시도해 주세요.', { action: { label: '다시 시도', retry: turn.message } });
      else if (s === 'setup_required') push('setup', turn.res.setup_hint || '설정 확인이 필요합니다.');
      else if (s === 'error') push('error', '요청을 처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요.', { action: { label: '다시 시도', retry: turn.message } });
      else if (s === 'clarify' && loc.mode === 'none') {
        locAttn.value = false;
        nextTick(() => { locAttn.value = true; setTimeout(() => { locAttn.value = false; }, 3800); });
      }
      // Tool 실패에 키 누락이 있으면 설정 안내 배너 (6-4 INVALID_KEY)
      if (s !== 'setup_required' && (turn.res.tool_errors || []).some((e) => e.code === 'INVALID_KEY')) {
        push('setup', turn.res.setup_hint || 'API 키 설정이 필요합니다. (.env 의 키 이름과 사용 설정을 확인해 주세요)');
      }
    }

    function retry(turn) { if (!busy.value) send(turn.message); }
    function onAlertAction(a) {
      closeAlert(a.id);
      if (a.action && a.action.retry) send(a.action.retry);
    }

    function newChat() {
      ssSet(SS_SESSION, null);
      sessionId.value = null;
      turns.value = [];
      openBundles.clear();
      highlight.turnId = null; highlight.seq = null;
      clearAlerts();
      if (mapInst) mapInst.clearCourse();
      focusInput();
    }

    function focusInput() { nextTick(() => inputEl.value && inputEl.value.focus()); }
    function scrollConv(where) {
      nextTick(() => {
        const el = convEl.value;
        if (!el) return;
        if (where === 'bottom') { el.scrollTop = el.scrollHeight; return; }
        const card = el.querySelector(`[data-turn="${where}"]`);
        if (card) el.scrollTop = card.offsetTop - el.offsetTop - 8;
      });
    }

    // ── 답변 카드 도우미 ────────────────────────────────────────────
    function showDetails(t) { return ['ok', 'infeasible'].includes(t.res.status); }
    function defaultAnswer(s) { return STATUS_DEFAULT_ANSWER[s] || STATUS_DEFAULT_ANSWER.ok; }
    // 답변 글 정리 (화면 표시만 — API 응답 answer 는 그대로):
    //  · 서버가 끝에 붙이는 "식당(보조 정보) / 근거 / 출처" 줄은 숨깁니다.
    //    같은 내용이 주변 식당 카드(④-4) · 실행 과정 패널(⑪) · 하단 출처 바(4-2)에 따로 있습니다.
    //  · LLM 이 쓰는 마크다운 강조(**굵게**)와 제목 기호(#)는 글자만 남깁니다 (v-html 을 쓰지 않으므로).
    const TAIL_PREFIX = /^\s*(식당\(보조 정보\)|근거|출처)\s*:/;
    const NOTE_LINE = /^\s*[-•*]?\s*\**안내\**\s*:\s*(.+?)\s*$/;
    const hasCourse = (t) => t.res.status === 'ok' && t.res.course && (t.res.course.stops || []).length > 0;

    // 코스가 있는 답변은 LLM 원문을 보여 주지 않고, 코스 필드로 만든 요약만 둡니다.
    // 코스 · 식당 · 제외 후보 · 안내는 아래 칸들이 응답 필드(course · shops · excluded · warnings)로 그립니다.
    function courseSummary(t) {
      const c = t.res.course;
      const n = c.stops.length;
      const meals = c.stops.filter((s) => s.meal).length;
      const lines = [`걸어서 돌 수 있는 ${n}곳 코스예요.` + (meals ? ` 식사 ${meals}곳을 포함했어요.` : '')];
      if (c.return_arrive) {
        const place = c.return_point || '출발 지점';
        const end = t.res.plan_draft && t.res.plan_draft.end_time;
        const gap = end ? Fmt.hmToMin(end) - Fmt.hmToMin(c.return_arrive) : null;
        lines.push(`${c.return_arrive}에 ${place}에 도착해요` + (gap != null && gap >= 0 ? ` (복귀 ${end}까지 여유 ${gap}분).` : '.'));
      }
      return lines.join('\n');
    }

    const stripMd = (ln) => ln.replace(/\*\*(.+?)\*\*/g, '$1').replace(/__(.+?)__/g, '$1').replace(/^\s{0,3}#{1,6}\s+/, '');
    // LLM 답변 원문 정리: 끝의 고정 줄은 빼고, 안내 상자가 있는 답변(ok · infeasible)은 "안내:" 줄도 뺍니다(안내 상자로 옮김)
    function rawAnswer(t) {
      const moveNotes = showDetails(t);
      return String(t.res.answer || '').split('\n')
        .filter((ln) => !TAIL_PREFIX.test(ln) && !(moveNotes && NOTE_LINE.test(ln)))
        .map(stripMd)
        .join('\n').replace(/\n{3,}/g, '\n\n').trim();
    }
    // 코스가 있는 답변은 코스 요약을 먼저 보여 주고 원문은 "AI 답변 전문 보기"로 접어 둡니다
    function answerText(t) {
      if (hasCourse(t)) return courseSummary(t);
      return rawAnswer(t) || defaultAnswer(t.res.status);
    }
    function warningsOf(t) {
      const w = (t.res.warnings || []).slice();
      // 원문의 "안내:" 줄(식사 제외 사유 · 야외 명소 현장 확인 등, warnings 에 없는 것)을 안내 상자로 옮깁니다
      if (showDetails(t)) {
        const norm = (x) => x.replace(/\s+/g, '').replace(/[.。]$/, '');
        const seen = new Set(w.map(norm));
        String(t.res.answer || '').split('\n').forEach((ln) => {
          const m = NOTE_LINE.exec(ln);
          if (!m) return;
          const text = m[1].replace(/\*\*(.+?)\*\*/g, '$1');
          if (!seen.has(norm(text))) { seen.add(norm(text)); w.push(text); }
        });
      }
      const ignored = (t.res.trace || []).some((e) => e.event === 'decision' && (e.payload || {}).kind === 'ignore_location');
      if (ignored) w.push('일본 밖 위치라 현재 위치를 쓰지 않았습니다.');
      return w;
    }
    function originName(t) {
      const o = t.res.course.origin_point;
      return (o && o.name) || (loc.mode === 'gps' ? '현재 위치' : '출발 지점');
    }
    function startTime(t) {
      const s = t.res.course.stops[0];
      if (!s) return '';
      const a = Fmt.hmToMin(s.arrive);
      return a == null ? '' : Fmt.minToHm(a - (s.walk_from_prev || 0));
    }
    function stopBadges(s) {
      const out = [];
      if (s.meal) out.push({ text: '식사', cls: 'b-meal' });
      else if (s.open_air) out.push({ text: `야외 · ${s.open_air}`, cls: 'b-outdoor', title: '영업시간 정보 없이 시간 제약 없음으로 계산했습니다' });
      else if (s.indoor) out.push({ text: '실내', cls: 'b-indoor' });
      else out.push({ text: '야외', cls: 'b-outdoor' });
      if (s.night) out.push({ text: '⚠ 밤', cls: 'b-warn' });
      if (s.lat == null || s.lng == null) out.push({ text: '지도에 표시 못 함', cls: 'b-nomap' });
      return out;
    }
    function shopBadge(st) {
      if (st === '가능') return { text: '✓ 가능', cls: 'b-ok' };
      if (st === '불가') return { text: '✕ 불가', cls: 'b-no' };
      return { text: st || '판단 불가', cls: 'b-unknown' };
    }
    // 원화 기준 한 줄: 엔 예산이 하나라도 있고 환율을 받았을 때만 (결정 10)
    function rateNoteOf(t) {
      const r = t.res.jpy_rate;
      if (!r) return '';
      const hasYen = (t.res.shops || []).some((s) => Fmt.krw(s.budget, r))
        || ((t.res.course && t.res.status === 'ok' && t.res.course.stops) || []).some((s) => s.meal && Fmt.krw(s.budget_name, r));
      return hasYen ? Fmt.rateNote(r) : '';
    }
    function toolName(tool) { return TOOL_NAMES[tool] || tool || '외부 API'; }
    function errorText(code) { return ERROR_TEXT[code] || '조회하지 못했습니다'; }

    // ── 지도 · 타임라인 연동 ────────────────────────────────────────
    function isSel(t, seq) { return highlight.turnId === t.id && highlight.seq === seq; }
    function selectStop(t, seq, fromMap = false) {
      if (highlight.turnId !== t.id && mapInst) mapInst.setCourse(t.res.course);   // 이전 답변의 코스를 다시 그림
      highlight.turnId = t.id;
      highlight.seq = seq;
      if (mapInst && !fromMap) mapInst.select(seq);
      if (fromMap) {
        mapInst.select(seq, { pan: false });
        nextTick(() => {
          const row = convEl.value && convEl.value.querySelector(`[data-stop="${t.id}-${seq}"]`);
          if (row) row.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
        });
      }
    }

    // ── 실행 과정 패널 ──────────────────────────────────────────────
    function openOnly(t) { openBundles.clear(); openBundles.add(t.id); }
    function isOpenBundle(t) { return openBundles.has(t.id); }
    function toggleBundle(t) { openBundles.has(t.id) ? openBundles.delete(t.id) : openBundles.add(t.id); }
    function replanCount(t) { return t.res ? (t.res.replan_points || []).length : 0; }
    function statusBadge(s) { return STATUS_BADGE[s] || { text: s, cls: 'b-unknown' }; }
    function short(m) { return m.length > 20 ? m.slice(0, 20) + '…' : m; }
    function secs(ms) { return ms == null ? '' : `${(ms / 1000).toFixed(1)}s`; }

    // ── M-01 저장 · M-04 겹침 ───────────────────────────────────────
    const saveTurn = ref(null);
    const saveTitle = ref('');
    const saving = ref(false);
    const saveError = ref('');
    const saveTitleError = ref('');
    const overlaps = ref([]);
    function openSave(t) {
      saveTurn.value = t;
      saveTitle.value = t.res.plan_draft.title || '즉흥 코스';
      saveError.value = '';
      saveTitleError.value = '';
    }
    function draftName(t, i) {
      const s = t.res.course && t.res.course.stops[i];
      return (s && s.name) || '이름 확인 불가';
    }
    function circled(n) { return '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳'[n - 1] || `${n}.`; }
    async function doSave() {
      if (saving.value || !saveTurn.value) return;
      const title = saveTitle.value.trim();
      saveTitleError.value = !title ? '제목을 적어 주세요.' : title.length > 100 ? '제목은 100자 이하로 적어 주세요.' : '';
      if (saveTitleError.value) return;
      saving.value = true;
      saveError.value = '';
      const t = saveTurn.value;
      const r = await Api.createPlan({ ...t.res.plan_draft, title });
      saving.value = false;
      if (!r.ok) {
        if (r.error.kind === 'validation' && r.error.fields.some((f) => f.path[0] === 'title')) saveTitleError.value = r.error.message;
        else saveError.value = r.error.message;
        return;
      }
      t.saved = true;
      saveTurn.value = null;
      push('success', '계획을 저장했습니다', { link: { href: `plans.html?id=${r.data.plan_id}`, text: '계획 보기' } });
      if (r.data.overlaps && r.data.overlaps.length) overlaps.value = r.data.overlaps;
    }

    // ── 시작 ────────────────────────────────────────────────────────
    onMounted(async () => {
      // 저장한 위치 → 위치 권한이 이미 있으면 현재 위치 → 없으면 일본 전체 (6-6 처음 상태)
      const saved = ssGet(SS_LOCATION);
      let restored = false;
      if (saved) {
        try {
          const v = JSON.parse(saved);
          if (v && ['gps', 'area', 'map'].includes(v.mode) && v.lat != null) {
            Object.assign(loc, v);
            if (v.mode === 'gps') Object.assign(gpsGuess, nearestArea(v.lat, v.lng));
            restored = true;
          }
        } catch (e) { /* 무시 */ }
      }
      if (!restored && navigator.permissions && navigator.permissions.query) {
        navigator.permissions.query({ name: 'geolocation' }).then((st) => { if (st.state === 'granted') useGps(true); }).catch(() => {});
      }

      MapKit.onAuthFailure(() => { mapState.value = 'error'; });
      try {
        mapInst = await MainMap.create(mapEl.value, {
          onSelect: (seq) => {
            const t = turns.value.find((x) => x.id === highlight.turnId) || turns.value.slice().reverse().find((x) => x.res && x.res.course);
            if (t) selectStop(t, seq, true);
          },
          onDrag: (d) => { dragging.value = d; },
        });
        mapInst.map.addListener('zoom_changed', () => { if (picking.value) updatePickCircle(); });
        if (mapState.value !== 'error') mapState.value = 'ready';
        if (loc.mode !== 'none') mapInst.setLocation(loc);
      } catch (e) {
        mapState.value = e && e.kind === 'no_key' ? 'no_key' : 'error';
      }
    });

    watch(mapState, (s) => { if (s !== 'ready') picking.value = false; });

    return {
      alerts, closeAlert, onAlertAction,
      loc, picking, pickError, dragging, locAttn, locHint, mapFolded, mapEl, mapState, pickCirclePx,
      cityOptions, cityShown, areaShown, areaOptions, locLabel,
      useGps, pickCity, pickArea, startPick, cancelPick, confirmPick, recenter,
      draft, turns, turnsDesc, busy, panelOpen, panelHead, examples, convEl, inputEl,
      fillExample, onEnter, send, retry, newChat,
      showDetails, defaultAnswer, answerText, rawAnswer, hasCourse, warningsOf, originName, startTime, stopBadges, shopBadge, rateNoteOf, toolName, errorText,
      safeUrl: Fmt.safeUrl, isSel, selectStop,
      isOpenBundle, toggleBundle, replanCount, statusBadge, short, secs,
      saveTurn, saveTitle, saving, saveError, saveTitleError, overlaps, openSave, draftName, circled, doSave,
    };
  },
});

registerCommon(app).mount('#app');
