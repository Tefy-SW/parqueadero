const $ = (id) => document.getElementById(id);
let simulador = { falla: false, auto: { activo: false } };

async function refrescar() {
  try {
    const [res, plano] = await Promise.all([API.get('/api/panel/resumen'), API.get('/api/panel/plano')]);
    $('k-titulo').textContent = `Total (P ${res.total})`;
    $('k-total').textContent = res.total; $('k-ocup').textContent = res.ocupados;
    $('k-libres').textContent = res.libres; $('k-res').textContent = res.reservados; $('k-desc').textContent = res.desconocidos;
    pintarEstadoMock($('estado-mock'), res.mock_online);
    $('banner').style.display = res.mock_online ? 'none' : 'block';
    dibujarPlano(plano, res.zonas);
  } catch (e) { $('banner').style.display = 'block'; $('banner').textContent = 'Sin conexion con el servicio central.'; }
  try { simulador = await API.get('/mock/simulador'); pintarSim(); } catch (_) { /* gateway sin mock */ }
}

function dibujarPlano(plano, zonas) {
  const cont = $('plano');
  const porZona = {};
  plano.forEach((p) => (porZona[p.zona] = porZona[p.zona] || []).push(p));
  cont.replaceChildren(...Object.keys(porZona).sort().map((z) => {
    const sec = document.createElement('div'); sec.className = 'zona';
    const h = document.createElement('h3');
    const r = zonas[z];
    h.innerHTML = '<span></span><small></small>';
    h.firstChild.textContent = `Zona ${z}`;
    h.lastChild.textContent = `${r.ocupados} ocupados / ${r.libres} libres / ${r.total}`;
    const celdas = document.createElement('div'); celdas.className = 'celdas';
    porZona[z].forEach((p) => {
      const c = document.createElement('div');
      c.className = `celda ${p.estado}` + (p.reservado && p.estado === 'LIBRE' ? ' reservado' : '') + (p.brazo_abierto ? ' brazo' : '');
      c.textContent = p.puesto.split('-')[1];
      c.title = `${p.puesto} - ${p.estado}` + (p.placa ? ` - ${p.placa}` : '') + (p.brazo_abierto ? ' - brazo abierto' : '');
      c.dataset.puesto = p.puesto; c.dataset.estado = p.estado;
      celdas.appendChild(c);
    });
    sec.append(h, celdas); return sec;
  }));
}

$('plano').addEventListener('click', async (ev) => {
  const c = ev.target.closest('.celda'); if (!c) return;
  const accion = c.dataset.estado === 'OCUPADO' ? 'liberar' : 'ocupar';
  try { await API.post(`/mock/sensor/${c.dataset.puesto}/${accion}`); } catch (e) { mostrarMensaje($('msg'), e.message, false); }
  setTimeout(refrescar, 2300);   // el servicio central sincroniza cada ~2 s
});

function pintarSim() {
  $('btn-auto').textContent = simulador.auto.activo ? 'Detener vehiculos automaticos' : 'Iniciar vehiculos automaticos';
  $('btn-falla').textContent = simulador.falla ? 'Restablecer el Mock' : 'Simular caida del Mock';
  $('sim-estado').textContent = simulador.falla ? 'Mock en falla simulada' : simulador.auto.activo ? 'Simulacion automatica activa' : '';
}

$('btn-auto').onclick = async () => {
  await API.post(simulador.auto.activo ? '/mock/auto/detener' : '/mock/auto/iniciar?intervalo=1.5'); refrescar();
};
$('btn-falla').onclick = async () => {
  await API.post(simulador.falla ? '/mock/falla/desactivar' : '/mock/falla/activar'); refrescar();
};
$('btn-reset').onclick = async () => {
  try { await API.post('/mock/reiniciar'); mostrarMensaje($('msg'), 'Sensores reiniciados.', true); }
  catch (e) { mostrarMensaje($('msg'), e.message, false); }
  refrescar();
};
refrescar(); setInterval(refrescar, 2000);
