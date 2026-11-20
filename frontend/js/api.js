// API 호출 · 오류 처리 (화면설계서 4-5절) — Vue 와 무관한 순수 함수
// 모든 함수는 예외를 던지지 않고 { ok, status, data, error } 를 돌려줍니다.
//   error = { kind: 'network' | 'not_found' | 'validation' | 'server', message, fields: [{ path, msg }] }
// 오류 원문 · 키는 화면에 넘기지 않습니다(NF3002). 서버가 만든 안내 문장(detail)만 씁니다.

const Api = (() => {
  // 화면(5500)과 같은 호스트의 8000 포트 — localhost · 127.0.0.1 어느 쪽으로 열어도 CORS 허용 목록과 맞습니다
  const BASE = `${location.protocol}//${location.hostname || 'localhost'}:8000`;

  const MSG = {
    network: '서버에 연결할 수 없습니다. 백엔드(포트 8000)가 켜져 있는지 확인해 주세요.',
    server: '요청을 처리하지 못했습니다. 잠시 뒤 다시 시도해 주세요.',
    validation: '입력값을 확인해 주세요.',
  };

  // pydantic 422 메시지 앞의 "Value error, " 같은 꼬리표를 떼어 사용자 문장만 남깁니다
  function cleanMsg(msg) {
    return String(msg || '').replace(/^(Value error|Assertion failed),\s*/i, '');
  }

  async function request(method, path, body) {
    let res;
    try {
      res = await fetch(BASE + path, {
        method,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (e) {
      return { ok: false, status: 0, data: null, error: { kind: 'network', message: MSG.network, fields: [] } };
    }
    let data = null;
    if (res.status !== 204) {
      try { data = await res.json(); } catch (e) { data = null; }
    }
    if (res.ok) return { ok: true, status: res.status, data, error: null };

    if (res.status === 404) {
      const message = data && typeof data.detail === 'string' ? data.detail : '대상을 찾지 못했습니다.';
      return { ok: false, status: 404, data: null, error: { kind: 'not_found', message, fields: [] } };
    }
    if (res.status === 422) {
      const list = data && Array.isArray(data.detail) ? data.detail : [];
      const fields = list.map((d) => ({
        path: (Array.isArray(d.loc) ? d.loc : []).filter((x) => x !== 'body'),
        msg: cleanMsg(d.msg),
      }));
      const message = fields.length ? fields.map((f) => f.msg).join(' ') : MSG.validation;
      return { ok: false, status: 422, data: null, error: { kind: 'validation', message, fields } };
    }
    return { ok: false, status: res.status, data: null, error: { kind: 'server', message: MSG.server, fields: [] } };
  }

  return {
    BASE,
    MSG,
    config: () => request('GET', '/api/config'),
    chat: (body) => request('POST', '/api/chat', body),
    listPlans: () => request('GET', '/api/plans'),
    getPlan: (id, names = true) => request('GET', `/api/plans/${encodeURIComponent(id)}${names ? '?names=true' : ''}`),
    getRoute: (id) => request('GET', `/api/plans/${encodeURIComponent(id)}/route`),
    createPlan: (body) => request('POST', '/api/plans', body),
    updatePlan: (id, body) => request('PUT', `/api/plans/${encodeURIComponent(id)}`, body),
    deletePlan: (id) => request('DELETE', `/api/plans/${encodeURIComponent(id)}`),
  };
})();
