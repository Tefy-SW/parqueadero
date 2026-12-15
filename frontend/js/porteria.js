const $ = (id) => document.getElementById(id);
const nodoTexto = (tag, texto, clase) => { const n = document.createElement(tag); n.textContent = texto; if (clase) n.className = clase; return n; };

setInterval(() => { $('fecha').value = new Date().toLocaleString('es-EC', { hour12: false }); }, 1000);
$('fecha').value = new Date().toLocaleString('es-EC', { hour12: false });

async function refrescar() {
  try {
    const [res, plano, activos, eventos] = await Promise.all([
      API.get('/api/panel/resumen'), API.get('/api/panel/plano'),
      API.get('/api/registros?activos=true'), API.get('/api/brazo/eventos?limit=15'),
    ]);
    $('k-total').textContent = res.total;
    $('k-disp').textContent = res.disponibles;
    $('k-ocup').textContent = res.ocupados;
    pintarEstadoMock($('estado-mock'), res.mock_online);
    llenarPuestos(plano);
    pintarActivos(activos);
    pintarEventos(eventos);
  } catch (e) {
    $('estado-mock').textContent = 'Sin conexion con el servicio central';
    $('estado-mock').classList.add('off');
  }
}

function llenarPuestos(plano) {
  const sel = $('puesto'), actual = sel.value;
  sel.replaceChildren(nodoTexto('option', 'Asignar automaticamente'));
  sel.firstChild.value = '';
  plano.filter((p) => p.estado === 'LIBRE' && !p.reservado).forEach((p) => {
    const o = nodoTexto('option', `${p.puesto} (zona ${p.zona})`); o.value = p.id; sel.appendChild(o);
  });
  sel.value = [...sel.options].some((o) => o.value === actual) ? actual : '';
}

function pintarActivos(lista) {
  const cont = $('activos');
  if (!lista.length) { cont.replaceChildren(nodoTexto('p', 'No hay vehiculos dentro.', 'vacio')); return; }
  const t = document.createElement('table');
  t.innerHTML = '<thead><tr><th>ID</th><th>Placa</th><th>Puesto</th><th>Entrada</th><th></th></tr></thead>';
  const tb = document.createElement('tbody');
  lista.forEach((r) => {
    const tr = document.createElement('tr');
    tr.append(nodoTexto('td', r.id), nodoTexto('td', r.placa, 'placa'), nodoTexto('td', r.puesto), nodoTexto('td', fmtHora(r.fecha_entrada)));
    const td = document.createElement('td');
    const b = nodoTexto('button', 'Registrar salida', 'suave');
    b.onclick = () => salida(r);
    td.appendChild(b); tr.appendChild(td); tb.appendChild(tr);
  });
  t.appendChild(tb); cont.replaceChildren(t);
}

function pintarEventos(lista) {
  $('eventos').replaceChildren(...lista.map((e) => {
    const li = document.createElement('li');
    li.append(nodoTexto('span', e.accion, 'tag ' + e.accion), nodoTexto('span', `${fmtHora(e.timestamp)} - ${e.detalle || ''}`));
    return li;
  }));
}

async function entrada() {
  const placa = $('placa').value.trim();
  if (placa.length < 3) return mostrarMensaje($('msg'), 'Escriba la placa del vehiculo.', false);
  $('btn-entrada').disabled = true;
  try {
    const cuerpo = { placa };
    if ($('puesto').value) cuerpo.espacio_id = Number($('puesto').value);
    const r = await API.post('/api/registros/entrada', cuerpo);
    $('rid').value = r.id; $('placa').value = '';
    mostrarMensaje($('msg'), `Entrada registrada: ${r.placa} en el puesto ${r.puesto}. Brazo abierto.`, true);
  } catch (e) { mostrarMensaje($('msg'), e.message, false); }
  $('btn-entrada').disabled = false; refrescar();
}

async function salida(r) {
  try {
    const t = await API.get(`/api/registros/${r.id}/tarifa`);
    if (!confirm(`${r.placa}: ${t.minutos} min. Total a cobrar: $${t.costo.toFixed(2)}. Cobrar y abrir el brazo?`)) return;
    const s = await API.post(`/api/registros/${r.id}/salida`);
    mostrarMensaje($('msg'), `${s.mensaje}. Cobrado $${s.costo.toFixed(2)} (${s.registro.referencia_pago || 'sin cargo'}).`, s.brazo_abierto);
  } catch (e) { mostrarMensaje($('msg'), e.message, false); }
  refrescar();
}

async function abrirManual() {
  const id = $('puesto').value;
  if (!id) return mostrarMensaje($('msg'), 'Elija un puesto para abrir su brazo.', false);
  try { await API.post(`/api/brazo/${id}/abrir`); mostrarMensaje($('msg'), 'Brazo abierto; se cerrara automaticamente.', true); }
  catch (e) { mostrarMensaje($('msg'), e.message, false); }
  refrescar();
}

// Captura (camara del navegador). El OCR de placas queda como mejora.
let stream = null;
$('btn-camara').onclick = async () => {
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: true });
    $('video').srcObject = stream; $('video').hidden = false; $('btn-capturar').disabled = false;
  } catch (e) { mostrarMensaje($('msg'), 'No se pudo acceder a la camara: ' + e.message, false); }
};
$('btn-capturar').onclick = () => {
  const v = $('video'), c = $('foto');
  c.width = v.videoWidth; c.height = v.videoHeight;
  c.getContext('2d').drawImage(v, 0, 0); c.hidden = false;
};

$('btn-entrada').onclick = entrada;
$('btn-abrir').onclick = abrirManual;
$('placa').addEventListener('keydown', (e) => { if (e.key === 'Enter') entrada(); });
refrescar(); setInterval(refrescar, 2000);
