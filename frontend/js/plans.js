// UI-02 계획 관리 화면 앱 (화면설계서 9절)
const { createApp, ref, reactive, computed, watch, onMounted } = Vue;

const NOT_FOUND = '그런 코스 계획이 없습니다.';

// 같은 날짜에 시간이 겹치는 계획 (서버 기준과 같게: 시작 < 상대 복귀 그리고 상대 시작 < 복귀)
function overlapSet(plans) {
  const ids = new Set();
  const m = Fmt.hmToMin;
  plans.forEach((a, i) => plans.slice(i + 1).forEach((b) => {
    if (a.plan_date === b.plan_date && m(a.start_time) < m(b.end_time) && m(b.start_time) < m(a.end_time)) {
      ids.add(a.plan_id); ids.add(b.plan_id);
    }
  }));
  return ids;
}

const app = createApp({
  setup() {
    const { alerts, push, close: closeAlert } = useAlerts();
    const plans = ref([]);
    const listLoading = ref(true);
    const listError = ref('');
    const selectedId = ref(null);
    const detail = ref(null);
    const legs = ref({});
    const detailLoading = ref(false);
    const detailError = ref('');
    const modal = ref(null);
    const busy = ref(false);
    const overlaps = ref([]);
    let loadSeq = 0;

    const groups = computed(() => {
      const out = [];
      plans.value.forEach((p) => {
        let g = out.find((x) => x.date === p.plan_date);
        if (!g) { g = { date: p.plan_date, items: [] }; out.push(g); }
        g.items.push(p);
      });
      return out;
    });
    const overlapIds = computed(() => overlapSet(plans.value));

    async function loadList() {
      listLoading.value = true;
      listError.value = '';
      const r = await Api.listPlans();
      listLoading.value = false;
      if (!r.ok) { listError.value = r.error.message; if (r.error.kind === 'network') push('error', r.error.message); return; }
      plans.value = r.data || [];
    }

    function setUrl(id) {
      const u = new URL(location.href);
      if (id == null) u.searchParams.delete('id'); else u.searchParams.set('id', id);
      history.replaceState(null, '', u);
    }

    // 상세는 열 때마다 다시 부릅니다(이름은 저장하지 않으므로, NF3007). 도보 시간은 /route 의 legs (결정 8)
    async function select(id) {
      selectedId.value = id;
      setUrl(id);
      const my = ++loadSeq;
      detailLoading.value = true;
      detailError.value = '';
      detail.value = null;
      legs.value = {};
      const [d, rt] = await Promise.all([Api.getPlan(id, true), Api.getRoute(id)]);
      if (my !== loadSeq) return;
      detailLoading.value = false;
      if (!d.ok) {
        if (d.error.kind === 'not_found') {
          push('error', NOT_FOUND);
          selectedId.value = null;
          setUrl(null);
          loadList();
        } else {
          detailError.value = d.error.message;
        }
        return;
      }
      detail.value = d.data;
      const map = {};
      if (rt.ok) (rt.data.legs || []).forEach((l) => { map[`${l.from_seq}-${l.to_seq}`] = l; });
      legs.value = map;
    }

    const firstSeq = computed(() => (detail.value && detail.value.items[0] ? detail.value.items[0].seq : 1));
    function legText(from, to) { return Fmt.leg(legs.value[`${from}-${to}`]); }
    function nextLeg(i) {
      const items = detail.value.items;
      if (i < items.length - 1) return legText(items[i].seq, items[i + 1].seq);
      return detail.value.return_point ? legText(items[i].seq, items.length + 1) : '';
    }
    const rateNote = computed(() => {
      const d = detail.value;
      if (!d || !d.jpy_rate) return '';
      return d.items.some((it) => it.source === 'hotpepper' && Fmt.krw(it.budget_name, d.jpy_rate)) ? Fmt.rateNote(d.jpy_rate) : '';
    });

    // ── M-02 수정 ───────────────────────────────────────────────────
    const form = ref(null);
    const fieldErr = reactive({});
    const rowErr = ref([]);
    const formTop = ref([]);
    let checked = false;
    let keySeq = 0;
    // 프로토타입처럼 장소 줄 오류는 모달 위 오류 상자에 모으고, 줄은 바탕 · 칸 테두리로 표시합니다
    const topMessages = computed(() => [...formTop.value, ...rowErr.value.filter(Boolean).map((e) => e.msg)]);

    function openEdit() {
      const d = detail.value;
      form.value = {
        title: d.title, area: d.area || '', plan_date: d.plan_date, start_time: d.start_time, end_time: d.end_time,
        items: d.items.map((it) => ({ key: ++keySeq, place_id: it.place_id, source: it.source, kind: it.kind,
          arrive: it.arrive, depart: it.depart,
          name: it.name || `이름 확인 불가 (${Fmt.shortId(it.place_id)})` })),
      };
      checked = false;
      clearErrors();
      modal.value = 'edit';
    }
    function clearErrors() {
      Object.keys(fieldErr).forEach((k) => delete fieldErr[k]);
      rowErr.value = [];
      formTop.value = [];
    }
    function move(i, d) {
      const arr = form.value.items;
      const j = i + d;
      if (j < 0 || j >= arr.length) return;
      [arr[i], arr[j]] = [arr[j], arr[i]];
    }
    function removeItem(i) { form.value.items.splice(i, 1); }

    // 화면 검사 (9-4): 서버와 같은 규칙을 먼저 검사해 칸 옆에 표시
    function validate() {
      clearErrors();
      const f = form.value;
      const m = Fmt.hmToMin;
      const title = f.title.trim();
      if (!title) fieldErr.title = '제목을 적어 주세요.';
      else if (title.length > 100) fieldErr.title = '제목은 100자 이하로 적어 주세요.';
      if (f.area.trim().length > 50) fieldErr.area = '지역은 50자 이하로 적어 주세요.';
      if (!f.plan_date) fieldErr.plan_date = '날짜를 골라 주세요.';
      if (m(f.start_time) == null) fieldErr.start_time = '시작 시각을 적어 주세요.';
      if (m(f.end_time) == null) fieldErr.end_time = '복귀 시각을 적어 주세요.';
      if (!fieldErr.start_time && !fieldErr.end_time && m(f.end_time) <= m(f.start_time)) fieldErr.end_time = '복귀 시각은 시작 시각보다 늦어야 합니다.';
      if (f.items.length > 20) formTop.value.push('장소는 20곳까지 저장할 수 있습니다.');
      const rows = [];
      let prev = m(f.start_time);
      f.items.forEach((it, i) => {
        const a = m(it.arrive), d = m(it.depart);
        const e = {};
        if (a == null) { e.arrive = true; e.msg = '도착 시각을 적어 주세요.'; }
        else if (d == null) { e.depart = true; e.msg = '출발 시각을 적어 주세요.'; }
        else if (d < a) { e.depart = true; e.msg = `${i + 1}번째 장소의 출발이 도착보다 빠릅니다.`; }
        else if (prev != null && a < prev) { e.arrive = true; e.msg = `${i + 1}번째 장소의 도착이 ${i ? '앞 장소의 출발' : '시작 시각'}보다 빠릅니다.`; }
        rows[i] = e.msg ? e : null;
        if (d != null) prev = d;
      });
      const end = m(f.end_time);
      const last = f.items.length ? m(f.items[f.items.length - 1].depart) : null;
      if (end != null && last != null && last > end && !rows[f.items.length - 1]) {
        rows[f.items.length - 1] = { depart: true, msg: '마지막 장소의 출발이 복귀 시각보다 늦습니다.' };
      }
      rowErr.value = rows;
      const n = Object.keys(fieldErr).length + rows.filter(Boolean).length + formTop.value.length;
      return n === 0;
    }
    watch(form, () => { if (checked && form.value) validate(); }, { deep: true });

    async function saveEdit() {
      if (busy.value) return;
      checked = true;
      if (!validate()) return;
      const d = detail.value, f = form.value;
      const point = (p) => (p ? { kind: p.kind, place_id: p.place_id, lat: p.lat, lng: p.lng } : null);
      const body = {
        title: f.title.trim(), plan_date: f.plan_date, start_time: f.start_time, end_time: f.end_time,
        area: f.area.trim() || null, source_session_id: d.source_session_id,
        origin: point(d.origin), return_point: point(d.return_point),
        items: f.items.map((it) => ({ place_id: it.place_id, source: it.source, kind: it.kind, arrive: it.arrive, depart: it.depart })),
      };
      busy.value = true;
      const r = await Api.updatePlan(d.plan_id, body);
      busy.value = false;
      if (!r.ok) {
        if (r.error.kind === 'validation') {
          clearErrors();
          r.error.fields.forEach((x) => {
            const [k, idx, sub] = x.path;
            if (k === 'items' && Number.isInteger(idx)) {
              const rows = rowErr.value.slice();
              rows[idx] = { [sub === 'depart' ? 'depart' : 'arrive']: true, msg: x.msg };
              rowErr.value = rows;
            } else if (['title', 'area', 'plan_date', 'start_time', 'end_time'].includes(k)) fieldErr[k] = x.msg;
            else formTop.value.push(x.msg);
          });
          if (!r.error.fields.length) formTop.value.push(r.error.message);
        } else if (r.error.kind === 'not_found') {
          modal.value = null;
          push('error', NOT_FOUND);
          selectedId.value = null; detail.value = null; setUrl(null);
          loadList();
        } else {
          formTop.value = [r.error.message];
        }
        return;
      }
      // 목록 · 상세에 바로 반영 (F3016) → 이름 · 도보 시간은 다시 조회
      const s = r.data;
      plans.value = plans.value.map((p) => (p.plan_id === s.plan_id
        ? { ...p, title: s.title, plan_date: s.plan_date, start_time: s.start_time, end_time: s.end_time, area: s.area,
            item_count: s.items.length, updated_at: s.updated_at } : p));
      detail.value = { ...detail.value, ...s, items: s.items.map((it) => ({ ...(detail.value.items.find((x) => x.place_id === it.place_id) || {}), ...it })),
        origin: detail.value.origin, return_point: detail.value.return_point };
      modal.value = null;
      push('success', '계획을 수정했습니다.');
      overlaps.value = s.overlaps || [];
      if (overlaps.value.length) modal.value = 'overlap';
      loadList();
      select(s.plan_id);
    }

    // ── M-03 삭제 ───────────────────────────────────────────────────
    async function doDelete() {
      if (busy.value || !detail.value) return;
      const id = detail.value.plan_id;
      busy.value = true;
      const r = await Api.deletePlan(id);
      busy.value = false;
      modal.value = null;
      if (!r.ok && r.error.kind !== 'not_found') { push('error', r.error.message); return; }
      plans.value = plans.value.filter((p) => p.plan_id !== id);
      selectedId.value = null;
      detail.value = null;
      setUrl(null);
      if (r.ok) push('success', '계획을 삭제했습니다.');
      else { push('error', NOT_FOUND); loadList(); }
    }

    function showOverlap() {
      const o = overlaps.value[0];
      modal.value = null;
      if (o) select(o.plan_id);
    }

    onMounted(async () => {
      await loadList();
      const id = Number(new URLSearchParams(location.search).get('id'));
      if (Number.isInteger(id) && id > 0) select(id);
    });

    return {
      alerts, closeAlert,
      plans, listLoading, listError, groups, overlapIds, loadList,
      selectedId, select, detail, detailLoading, detailError, firstSeq, legText, nextLeg, rateNote,
      modal, busy, overlaps, showOverlap,
      form, fieldErr, rowErr, formTop, topMessages, openEdit, move, removeItem, saveEdit, doDelete,
      safeUrl: Fmt.safeUrl, shortId: Fmt.shortId, mmdd: Fmt.mmddhhmm,
      kind: (k) => KIND_NAMES[k] || { text: k, cls: 'b-act' },
      circled: (n) => '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳'[n - 1] || `${n}.`,
    };
  },
});

registerCommon(app).mount('#app');
