// 공통 Vue 컴포넌트 · 표시용 함수 (화면설계서 4-4 · 4-5 · 13절)
// 각 페이지에서 registerCommon(app) 으로 등록합니다. 서버 값은 보간 · 속성 바인딩으로만 넣습니다(v-html 없음).

// ── 표시용 순수 함수 ─────────────────────────────────────────────
const Fmt = {
  // 외부 링크는 http(s) 만 (4-5)
  safeUrl(u) {
    return typeof u === 'string' && /^https?:\/\//i.test(u.trim()) ? u.trim() : null;
  },
  hmToMin(hm) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(hm || '');
    return m ? Number(m[1]) * 60 + Number(m[2]) : null;
  },
  minToHm(n) {
    if (n == null || Number.isNaN(n)) return '';
    const v = ((n % 1440) + 1440) % 1440;
    return String(Math.floor(v / 60)).padStart(2, '0') + ':' + String(v % 60).padStart(2, '0');
  },
  // "2026-11-20T14:10:00+09:00" → "11-20 14:10"
  mmddhhmm(iso) {
    const m = /^\d{4}-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso || '');
    return m ? `${m[1]}-${m[2]} ${m[3]}:${m[4]}` : '';
  },
  shortId(id) {
    return String(id || '').slice(0, 8);
  },
  // 도보 구간 "12분 · 850m" / "15분 · 1.1km"
  leg(leg) {
    if (!leg) return '';
    const parts = [];
    if (leg.duration_min != null) parts.push(`${leg.duration_min}분`);
    if (leg.distance_m != null) parts.push(Fmt.distance(leg.distance_m));
    return parts.join(' · ');
  },
  distance(m) {
    if (m == null) return '';
    return m < 1000 ? `${Math.round(m)}m` : `${(m / 1000).toFixed(m < 10000 ? 2 : 1).replace(/\.?0+$/, '')}km`;
  },
  // HotPepper 예산 구간 "1001～1500円" · "～500円" · "30001円～" → { lo, hi } (엔)
  budgetRange(name) {
    if (!name) return null;
    const s = String(name).replace(/[,，]/g, '');
    const m = /^\s*(\d+)?\s*円?\s*[～〜~\-ー]\s*(\d+)?\s*円?\s*$/.exec(s);
    if (m && (m[1] || m[2])) return { lo: m[1] ? Number(m[1]) : null, hi: m[2] ? Number(m[2]) : null };
    const one = /^\s*(\d+)\s*円\s*$/.exec(s);
    return one ? { lo: Number(one[1]), hi: Number(one[1]) } : null;
  },
  // 엔 구간 × 환율 → "9,100~13,700원" (백 원 단위 반올림, 16절 결정 10). 계산할 수 없으면 null
  krw(budgetName, rate) {
    const r = Fmt.budgetRange(budgetName);
    const k = rate && rate.krw_per_jpy;
    if (!r || !k) return null;
    const won = (yen) => (Math.round((yen * k) / 100) * 100).toLocaleString('ko-KR');
    if (r.lo != null && r.hi != null) return r.lo === r.hi ? `${won(r.lo)}원` : `${won(r.lo)}~${won(r.hi)}원`;
    if (r.hi != null) return `${won(r.hi)}원 이하`;
    return `${won(r.lo)}원 이상`;
  },
  rateNote(rate) {
    if (!rate || !rate.krw_per_jpy) return '';
    const per100 = Math.round(rate.krw_per_jpy * 100).toLocaleString('ko-KR');
    return `원화는 ${rate.used_date} 한국은행 매매기준율(100엔 = ${per100}원)로 어림한 값이에요.`
      + (rate.estimated ? ' (그날 고시 전이라 가장 가까운 영업일 값)' : '');
  },
};

// ── 알림 배너 상태 (4-4: 성공은 4초 뒤 자동으로 닫힘) ─────────────────
function useAlerts() {
  const { ref } = Vue;
  const alerts = ref([]);
  let seq = 0;
  function push(type, text, extra = {}) {
    // 같은 문구가 이미 떠 있으면 다시 쌓지 않습니다
    const same = alerts.value.find((a) => a.type === type && a.text === text);
    if (same) close(same.id);
    const id = ++seq;
    alerts.value.push({ id, type, text, ...extra });
    if (type === 'success') setTimeout(() => close(id), 4000);
    return id;
  }
  function close(id) {
    alerts.value = alerts.value.filter((a) => a.id !== id);
  }
  function clear(type) {
    alerts.value = type ? alerts.value.filter((a) => a.type !== type) : [];
  }
  return { alerts, push, close, clear };
}

// 고정 아이콘 (템플릿 분기로 그립니다 — innerHTML 을 쓰지 않음)
const IconSvg = {
  props: { name: { type: String, required: true } },
  template: `
    <svg v-if="name === 'flag'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 21V4"></path><path d="M6.5 4h11l-2 4 2 4h-11"></path></svg>
    <svg v-else-if="name === 'walk'" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="13" cy="4" r="2"></circle><path d="M10 21l2-6 3 3v3M9 12l2-4 4 3 3 1M11 8l-3 4"></path></svg>
    <svg v-else-if="name === 'info'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#9A6B00" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 11v5M12 8h.01"></path></svg>
    <svg v-else-if="name === 'warn'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#9A6B00" stroke-width="2" aria-hidden="true"><path d="M12 3l10 18H2z"></path><path d="M12 10v4M12 17h.01"></path></svg>
    <svg v-else-if="name === 'err'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FF0000" stroke-width="2" aria-hidden="true"><path d="M12 3l10 18H2z"></path><path d="M12 10v4M12 17h.01"></path></svg>
    <svg v-else-if="name === 'refresh'" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"></path></svg>
    <svg v-else-if="name === 'map'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 4L3 6v14l6-2 6 2 6-2V4l-6 2z"></path><path d="M9 4v14M15 6v14"></path></svg>
    <svg v-else-if="name === 'pin'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 21s-7-6.5-7-12a7 7 0 0 1 14 0c0 5.5-7 12-7 12z"></path><circle cx="12" cy="9" r="2.5"></circle></svg>
    <svg v-else-if="name === 'gps'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v3M12 19v3M2 12h3M19 12h3"></path></svg>
    <svg v-else-if="name === 'back'" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M15 18l-6-6 6-6"></path></svg>`,
};

// ── 상단 바 · 하단 출처 바 ─────────────────────────────────────────
const AppHeader = {
  props: { active: { type: String, default: '' } },
  template: `
    <header class="topbar">
      <a class="brand" href="index.html" aria-label="ころ — 어쩌다 마주친 일본, 대화 화면으로">
        <img src="assets/logo.png" alt="ころ">
        <span>어쩌다 마주친 일본</span>
      </a>
      <nav class="nav" aria-label="주 메뉴">
        <a href="index.html" :aria-current="active === 'chat' ? 'page' : null">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 5h16v11H8l-4 4z"></path></svg>대화</a>
        <a href="plans.html" :aria-current="active === 'plans' ? 'page' : null">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="4" y="5" width="16" height="15" rx="2"></rect><path d="M4 10h16M9 3v4M15 3v4"></path></svg><span class="long">내 </span>계획</a>
      </nav>
    </header>`,
};

// 출처 표기는 모든 화면 하단 바에만 (4-2). HotPepper 크레딧은 「ご利用案内」 텍스트 형식 HTML 을 그대로 쓰고
// 브라우저 번역에서 제외합니다 (translate="no" + notranslate, 4-2-1)
const AppFooter = {
  template: `
    <footer class="footer">
      <span>장소 정보: Google Maps</span>
      <span>식당 정보: <span class="credit-hotpepper notranslate" translate="no">Powered by <a href="http://webservice.recruit.co.jp/">ホットペッパーグルメ Webサービス</a></span></span>
      <span>Weather data: OpenWeather</span>
      <span>환율: 한국은행 ECOS</span>
    </footer>`,
};

// ── 알림 배너 ───────────────────────────────────────────────────
const AlertStack = {
  props: { alerts: { type: Array, default: () => [] } },
  emits: ['close', 'action'],
  template: `
    <div class="alerts" aria-live="polite">
      <div v-for="a in alerts" :key="a.id" class="alert" :class="'alert-' + a.type"
           :role="a.type === 'error' || a.type === 'warning' || a.type === 'setup' ? 'alert' : 'status'">
        <b>{{ a.text }}</b>
        <span class="alert-actions">
          <a v-if="a.link" :href="a.link.href">{{ a.link.text }}</a>
          <button v-if="a.action" type="button" class="alert-link" @click="$emit('action', a)">{{ a.action.label }}</button>
          <button type="button" class="x" aria-label="닫기" @click="$emit('close', a.id)">×</button>
        </span>
      </div>
    </div>`,
};

// ── 모달 (4-4: 바깥 클릭 · Esc로 닫힘, 처리 중에는 닫히지 않음 / 13절: 포커스를 모달 안에 둠) ──
const ModalDialog = {
  props: {
    title: { type: String, required: true },
    busy: { type: Boolean, default: false },
    role: { type: String, default: 'dialog' },
    wide: { type: Boolean, default: false },
  },
  emits: ['close'],
  setup(props, { emit }) {
    const { ref, onMounted, onBeforeUnmount, nextTick } = Vue;
    const box = ref(null);
    const titleId = 'm-' + Math.random().toString(36).slice(2, 8);
    let before = null;
    const focusables = () => Array.from(box.value ? box.value.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])') : []);
    function tryClose() { if (!props.busy) emit('close'); }
    function onKey(e) {
      if (e.key === 'Escape') { e.stopPropagation(); tryClose(); return; }
      if (e.key !== 'Tab') return;
      const f = focusables();
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
    onMounted(async () => {
      before = document.activeElement;
      await nextTick();
      const auto = box.value && box.value.querySelector('[data-autofocus], input, textarea');
      (auto || focusables()[0] || box.value).focus();
    });
    onBeforeUnmount(() => { if (before && before.focus) before.focus(); });
    return { box, titleId, tryClose, onKey };
  },
  template: `
    <div class="modal-back" @mousedown.self="tryClose" @keydown="onKey">
      <div ref="box" class="modal" :class="{ 'edit-modal': wide }" :role="role" aria-modal="true" :aria-labelledby="titleId" tabindex="-1">
        <h2 :id="titleId">{{ title }}</h2>
        <slot></slot>
        <div class="modal-actions"><slot name="actions"></slot></div>
      </div>
    </div>`,
};

// ── 드롭다운 (4-4: 버튼 + role="listbox", ↑↓ 이동 · Enter 선택 · Esc 닫기, 닫으면 버튼으로 포커스) ──
const DropdownSelect = {
  props: {
    label: { type: String, required: true },
    modelValue: { type: String, default: '' },
    options: { type: Array, default: () => [] },
    disabled: { type: Boolean, default: false },
    placeholder: { type: String, default: '선택' },
    on: { type: Boolean, default: false },
  },
  emits: ['update:modelValue', 'select'],
  setup(props, { emit }) {
    const { ref, nextTick, onMounted, onBeforeUnmount } = Vue;
    const open = ref(false);
    const active = ref(0);
    const root = ref(null);
    const trigger = ref(null);
    const listId = 'dd-' + Math.random().toString(36).slice(2, 8);
    function focusActive() {
      nextTick(() => {
        const items = root.value ? root.value.querySelectorAll('.dd-item') : [];
        if (items[active.value]) items[active.value].focus();
      });
    }
    function toggle() {
      if (props.disabled) return;
      open.value = !open.value;
      if (open.value) {
        const i = props.options.indexOf(props.modelValue);
        active.value = i >= 0 ? i : 0;
        focusActive();
      }
    }
    function close(refocus = true) {
      open.value = false;
      if (refocus && trigger.value) trigger.value.focus();
    }
    function pick(opt) {
      emit('update:modelValue', opt);
      emit('select', opt);
      close();
    }
    function onKey(e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); active.value = Math.min(props.options.length - 1, active.value + 1); focusActive(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); active.value = Math.max(0, active.value - 1); focusActive(); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
      else if (e.key === 'Tab') { close(false); }
    }
    function onTriggerKey(e) {
      if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !open.value) { e.preventDefault(); toggle(); }
    }
    function onDoc(e) { if (open.value && root.value && !root.value.contains(e.target)) close(false); }
    onMounted(() => document.addEventListener('mousedown', onDoc));
    onBeforeUnmount(() => document.removeEventListener('mousedown', onDoc));
    return { open, active, root, trigger, listId, toggle, pick, onKey, onTriggerKey };
  },
  template: `
    <div class="dd" ref="root">
      <button ref="trigger" type="button" class="dd-trigger" :class="{ on }" :disabled="disabled"
              aria-haspopup="listbox" :aria-expanded="open ? 'true' : 'false'" :aria-controls="listId"
              :aria-label="label + ': ' + (modelValue || placeholder)"
              @click="toggle" @keydown="onTriggerKey">
        <span class="dd-label">{{ label }}</span>
        <span class="dd-value" :class="{ empty: !modelValue }">{{ modelValue || placeholder }}</span>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"></path></svg>
      </button>
      <ul v-if="open" :id="listId" class="dd-menu" role="listbox" :aria-label="label" @keydown="onKey">
        <li v-for="(o, i) in options" :key="o" role="presentation">
          <button type="button" role="option" class="dd-item" :class="{ active: i === active }"
                  :aria-selected="o === modelValue ? 'true' : 'false'" @click="pick(o)">
            <span>{{ o }}</span>
            <svg v-if="o === modelValue" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"></path></svg>
          </button>
        </li>
      </ul>
    </div>`,
};

const LoadingIndicator = {
  props: { text: { type: String, default: '불러오는 중…' } },
  template: '<div class="loading" role="status"><span class="spin" aria-hidden="true"></span><span>{{ text }}</span></div>',
};

const EmptyState = {
  props: { text: { type: String, required: true } },
  template: '<div class="empty"><p style="margin:0">{{ text }}</p><slot></slot></div>',
};

// 식당 장르 · 예산 · 원화 한 줄 (5-3 · 9-2 ⑤ · 10-4 ③): "라멘 (ラーメン) · 1001～1500円 (약 8,400~12,500원)"
// 장르 원문은 lang="ja" 그대로, 한국어는 GENRE_KO 에 있을 때만 옆에 덧붙입니다(결정 11)
const ShopInfo = {
  props: { genre: String, genreCode: String, budget: String, rate: Object },
  computed: {
    ko() { return this.genre ? genreKo(this.genreCode) : null; },
    won() { return this.budget ? Fmt.krw(this.budget, this.rate) : null; },
  },
  template: `
    <span class="shop-line">
      <template v-if="genre"><template v-if="ko">{{ ko }} (<span lang="ja">{{ genre }}</span>)</template><span v-else lang="ja">{{ genre }}</span> · </template>
      <template v-if="budget">{{ budget }}<span v-if="won" class="krw">{{ ' (약 ' + won + ')' }}</span></template>
      <template v-else>예산 확인 불가</template>
    </span>`,
};

function registerCommon(app) {
  app.component('icon-svg', IconSvg);
  app.component('app-header', AppHeader);
  app.component('app-footer', AppFooter);
  app.component('alert-stack', AlertStack);
  app.component('modal-dialog', ModalDialog);
  app.component('dropdown-select', DropdownSelect);
  app.component('loading-indicator', LoadingIndicator);
  app.component('empty-state', EmptyState);
  app.component('shop-info', ShopInfo);
  return app;
}
