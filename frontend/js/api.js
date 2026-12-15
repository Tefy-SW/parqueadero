const API = {
  async req(metodo, url, cuerpo) {
    const r = await fetch(url, {
      method: metodo,
      headers: cuerpo ? { 'Content-Type': 'application/json' } : {},
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    });
    let data = null;
    try { data = await r.json(); } catch (_) { /* sin cuerpo */ }
    if (!r.ok) {
      const d = data && data.detail;
      throw new Error(typeof d === 'string' ? d : d ? JSON.stringify(d) : `Error ${r.status}`);
    }
    return data;
  },
  get: (u) => API.req('GET', u),
  post: (u, b) => API.req('POST', u, b),
};

function fmtHora(iso) {
  if (!iso) return '-';
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z');
  return d.toLocaleString('es-EC', { hour12: false });
}

function mostrarMensaje(el, texto, ok) {
  el.textContent = texto;
  el.className = 'msg ' + (ok ? 'ok' : 'err');
}

function pintarEstadoMock(el, online) {
  el.textContent = online ? 'Sensores en linea' : 'Sensores sin conexion';
  el.classList.toggle('off', !online);
}
