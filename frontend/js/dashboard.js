"use strict";
const $ = (id) => document.getElementById(id);
let simulador = null;
let puestos = [];
let centralOnline = false;
let mockOnline = false;
let ocupado = false;
let actualizando = false;
let firmaPlano = "";
let ultimaActualizacion = null;

// Timeout local al Dashboard: no modifica el cliente compartido con Portería.
async function solicitar(url, metodo = "GET") {
  const control = new AbortController();
  const timeout = setTimeout(() => control.abort(), 10000);
  try {
    const respuesta = await fetch(url, {
      method: metodo,
      signal: control.signal,
      cache: "no-store",
    });
    const datos = await respuesta.json().catch(() => null);
    if (!respuesta.ok)
      throw new Error(
        typeof datos?.detail === "string"
          ? datos.detail
          : `Error del servicio (${respuesta.status})`,
      );
    if (datos === null)
      throw new Error("El servicio devolvió una respuesta inválida.");
    return datos;
  } catch (error) {
    if (error.name === "AbortError")
      throw new Error("El servicio tardó demasiado en responder.");
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

function aviso(texto) {
  $("banner").textContent = texto;
  $("banner").hidden = !texto;
}

async function refrescar() {
  if (actualizando) return;
  actualizando = true;
  $("btn-refresh").disabled = true;
  try {
    await Promise.all([refrescarPanel(), refrescarSimulador()]);
  } finally {
    actualizando = false;
    $("btn-refresh").disabled = false;
    controles();
    dibujarPlano();
  }
}

async function refrescarPanel() {
  try {
    const [res, plano] = await Promise.all([
      solicitar("/api/panel/resumen"),
      solicitar("/api/panel/plano"),
    ]);
    if (
      !Array.isArray(plano) ||
      !["total", "ocupados", "libres", "reservados", "desconocidos"].every(
        (k) => Number.isFinite(res?.[k]),
      )
    ) {
      throw new Error("Formato inesperado en la API del panel.");
    }
    centralOnline = true;
    mockOnline = res.mock_online === true;
    puestos = plano;
    for (const [id, valor] of Object.entries({
      "k-total": res.total,
      "k-ocup": res.ocupados,
      "k-libres": res.libres,
      "k-res": res.reservados,
      "k-desc": res.desconocidos,
    }))
      $(id).textContent = valor;
    $("disponibles").textContent =
      `${res.disponibles} disponibles para ingreso`;
    const porcentaje = res.total
      ? Math.round((res.ocupados / res.total) * 100)
      : 0;
    $("ocupacion").value = porcentaje;
    $("ocupacion-texto").textContent =
      `${porcentaje}% de ocupación${res.desconocidos ? " · lectura parcial" : ""}`;
    pintarEstadoMock($("estado-mock"), mockOnline);
    aviso(
      mockOnline
        ? ""
        : "Sin lectura de sensores. El servicio central marca los puestos sin lectura tras confirmar la desconexión. Las entradas están bloqueadas.",
    );
    ultimaActualizacion = new Date();
    $("actualizado").textContent =
      `Actualizado ${ultimaActualizacion.toLocaleTimeString("es-EC")}`;
    actualizarZonas();
  } catch (error) {
    centralOnline = false;
    $("estado-mock").textContent = "Sin conexión al servicio central";
    $("estado-mock").classList.add("off");
    aviso(
      `No se pudo actualizar el panel: ${error.message} ${ultimaActualizacion ? "Se conserva la última lectura; los datos pueden estar desactualizados." : "Todavía no hay datos disponibles."}`,
    );
    $("actualizado").textContent = ultimaActualizacion
      ? `Última lectura ${ultimaActualizacion.toLocaleTimeString("es-EC")} · sin actualizar`
      : "Sin datos del servicio central";
  }
}

async function refrescarSimulador() {
  try {
    const estado = await solicitar("/mock/simulador");
    if (
      typeof estado?.falla !== "boolean" ||
      typeof estado?.auto?.activo !== "boolean"
    )
      throw new Error("Estado inválido");
    simulador = estado;
    $("btn-auto").textContent = estado.auto.activo
      ? "Detener vehículos automáticos"
      : "Iniciar vehículos automáticos";
    $("btn-auto").setAttribute("aria-pressed", String(estado.auto.activo));
    $("btn-falla").textContent = estado.falla
      ? "Restablecer el Mock"
      : "Simular caída del Mock";
    $("btn-falla").setAttribute("aria-pressed", String(estado.falla));
    $("sim-estado").textContent = estado.falla
      ? "Mock en falla simulada"
      : estado.auto.activo
        ? "Simulación automática activa"
        : "Simulador disponible · automático detenido";
  } catch (error) {
    simulador = null;
    $("sim-estado").textContent = `Simulador no disponible: ${error.message}`;
  }
}

function controles() {
  for (const id of ["btn-auto", "btn-falla", "btn-reset"])
    $(id).disabled = ocupado || !simulador;
}

function actualizarZonas() {
  const zonas = [...new Set(puestos.map((p) => p.zona))].sort();
  const selector = $("zona-filtro");
  if (JSON.stringify(zonas) === selector.dataset.zonas) return;
  const previa = selector.value;
  selector.replaceChildren(
    new Option("Todas las zonas", ""),
    ...zonas.map((z) => new Option(`Zona ${z}`, z)),
  );
  selector.value = zonas.includes(previa) ? previa : "";
  selector.dataset.zonas = JSON.stringify(zonas);
}

function nodo(tag, clase, texto) {
  const el = document.createElement(tag);
  if (clase) el.className = clase;
  if (texto !== undefined) el.textContent = texto;
  return el;
}

function dibujarPlano() {
  const filtro = $("zona-filtro").value;
  const buscar = $("buscar").value.trim().toLocaleLowerCase();
  const visibles = puestos.filter(
    (p) =>
      (!filtro || p.zona === filtro) &&
      `${p.puesto} ${p.placa || ""}`.toLocaleLowerCase().includes(buscar),
  );
  $("resultado").textContent =
    `${visibles.length} de ${puestos.length} puestos`;
  const bloqueado =
    ocupado || !centralOnline || !mockOnline || !simulador || simulador.falla;
  const firma = JSON.stringify([visibles, bloqueado]);
  if (firmaPlano === firma) return;
  firmaPlano = firma;
  const foco = document.activeElement?.dataset.puesto;
  const anteriores = new Map(
    [...$("plano").querySelectorAll('.celda[tabindex="0"]')].map((c) => [
      c.dataset.zona,
      c.dataset.puesto,
    ]),
  );
  const fragmento = document.createDocumentFragment();
  for (const zona of [...new Set(visibles.map((p) => p.zona))].sort()) {
    const lista = visibles
      .filter((p) => p.zona === zona)
      .sort((a, b) =>
        a.puesto.localeCompare(b.puesto, "es", { numeric: true }),
      );
    const todos = puestos.filter((p) => p.zona === zona);
    const nOcupados = todos.filter((p) => p.estado === "OCUPADO").length;
    const disponibles = todos.filter(
      (p) => p.estado === "LIBRE" && !p.reservado,
    ).length;
    const sec = nodo("section", "zona");
    sec.setAttribute("aria-label", `Zona ${zona}`);
    const cab = nodo("div", "zona-cabecera");
    cab.append(
      nodo("h3", "", `Zona ${zona}`),
      nodo(
        "small",
        "",
        `${disponibles} disponibles · ${nOcupados}/${todos.length} ocupados`,
      ),
    );
    const patio = nodo("div", "estacionamiento");
    const tabPuesto = lista.some((p) => p.puesto === foco)
      ? foco
      : lista.some((p) => p.puesto === anteriores.get(zona))
        ? anteriores.get(zona)
        : lista[0].puesto;
    for (let i = 0; i < lista.length; i += 20) {
      const fila = nodo("div", "fila-puestos");
      lista.slice(i, i + 20).forEach((p) => {
        const estado =
          p.estado === "OCUPADO"
            ? "OCUPADO"
            : p.estado === "LIBRE"
              ? p.reservado
                ? "RESERVADO"
                : "LIBRE"
              : "DESCONOCIDO";
        const nombres = {
          LIBRE: "Libre",
          OCUPADO: "Ocupado",
          RESERVADO: "Reservado",
          DESCONOCIDO: "Sin lectura",
        };
        const simbolos = {
          LIBRE: "✓",
          OCUPADO: "●",
          RESERVADO: "R",
          DESCONOCIDO: "?",
        };
        const c = nodo("button", `celda ${estado}`);
        c.type = "button";
        c.dataset.puesto = p.puesto;
        c.dataset.zona = zona;
        c.dataset.estado = p.estado;
        c.tabIndex = p.puesto === tabPuesto ? 0 : -1;
        c.setAttribute(
          "aria-disabled",
          String(Boolean(bloqueado || estado === "DESCONOCIDO")),
        );
        const accion = p.estado === "OCUPADO" ? "liberar" : "ocupar";
        c.setAttribute(
          "aria-label",
          `${p.puesto}: ${nombres[estado]}${p.placa ? `, placa ${p.placa}` : ""}, brazo ${p.brazo_abierto ? "abierto" : "cerrado"}. ${bloqueado || estado === "DESCONOCIDO" ? "Cambio no disponible" : `Activar para ${accion} sensor`}.`,
        );
        c.title = c.getAttribute("aria-label");
        c.append(
          nodo("span", "numero", p.puesto.slice(p.puesto.lastIndexOf("-") + 1)),
        );
        const icono = nodo(
          "span",
          estado === "OCUPADO" ? "vehiculo" : "icono",
          estado === "OCUPADO" ? "" : simbolos[estado],
        );
        icono.setAttribute("aria-hidden", "true");
        c.append(
          icono,
          nodo("span", "estado-puesto", nombres[estado]),
          nodo(
            "span",
            `brazo${p.brazo_abierto ? "" : " cerrado"}`,
            p.brazo_abierto ? "↗ Abierto" : "— Cerrado",
          ),
        );
        fila.append(c);
      });
      patio.append(fila);
      const carril = nodo("div", "carril");
      carril.setAttribute("aria-hidden", "true");
      carril.append(
        nodo("span", "", "→"),
        nodo("span", "", i === 0 ? "CIRCULACIÓN" : "PASO LIBRE"),
        nodo("span", "", "→"),
      );
      patio.append(carril);
    }
    sec.append(cab, patio);
    fragmento.append(sec);
  }
  if (!visibles.length)
    fragmento.append(
      nodo(
        "p",
        "vacio",
        puestos.length
          ? "No hay puestos que coincidan con la búsqueda."
          : centralOnline
            ? "No hay puestos registrados."
            : "Esperando conexión con el servicio central.",
      ),
    );
  $("plano").replaceChildren(fragmento);
  if (foco)
    [...$("plano").querySelectorAll(".celda")]
      .find((c) => c.dataset.puesto === foco)
      ?.focus({ preventScroll: true });
}

$("plano").addEventListener("keydown", (ev) => {
  const celda = ev.target.closest(".celda");
  if (
    !celda ||
    ![
      "ArrowLeft",
      "ArrowRight",
      "ArrowUp",
      "ArrowDown",
      "Home",
      "End",
    ].includes(ev.key)
  )
    return;
  ev.preventDefault();
  const celdas = [...celda.closest(".zona").querySelectorAll(".celda")];
  const columnas = getComputedStyle(
    celda.parentElement,
  ).gridTemplateColumns.split(" ").length;
  const indice = celdas.indexOf(celda);
  const destino =
    ev.key === "Home"
      ? 0
      : ev.key === "End"
        ? celdas.length - 1
        : indice +
          {
            ArrowLeft: -1,
            ArrowRight: 1,
            ArrowUp: -columnas,
            ArrowDown: columnas,
          }[ev.key];
  const siguiente = celdas[Math.max(0, Math.min(celdas.length - 1, destino))];
  celda.tabIndex = -1;
  siguiente.tabIndex = 0;
  siguiente.focus();
});

async function ejecutar(url, mensaje) {
  if (ocupado) return;
  ocupado = true;
  controles();
  dibujarPlano();
  try {
    await solicitar(url, "POST");
    mostrarMensaje(
      $("msg"),
      `${mensaje} El plano se actualizará al sincronizar los sensores.`,
      true,
    );
  } catch (error) {
    mostrarMensaje(
      $("msg"),
      `No se pudo completar la acción: ${error.message}`,
      false,
    );
  } finally {
    ocupado = false;
    await refrescar();
  }
}

$("plano").addEventListener("click", (ev) => {
  const c = ev.target.closest(".celda");
  if (!c || c.getAttribute("aria-disabled") === "true") return;
  const puesto = c.dataset.puesto;
  const accion = c.dataset.estado === "OCUPADO" ? "liberar" : "ocupar";
  ejecutar(
    `/mock/sensor/${encodeURIComponent(puesto)}/${accion}`,
    `Sensor ${puesto}: orden de ${accion} confirmada.`,
  );
});
$("btn-auto").onclick = () =>
  simulador &&
  ejecutar(
    simulador.auto.activo
      ? "/mock/auto/detener"
      : "/mock/auto/iniciar?intervalo=1.5",
    simulador.auto.activo
      ? "Vehículos automáticos detenidos."
      : "Vehículos automáticos iniciados.",
  );
$("btn-falla").onclick = () =>
  simulador &&
  ejecutar(
    simulador.falla ? "/mock/falla/desactivar" : "/mock/falla/activar",
    simulador.falla ? "Mock restablecido." : "Caída del Mock activada.",
  );
$("btn-reset").onclick = () =>
  ejecutar("/mock/reiniciar", "Sensores reiniciados.");
$("btn-refresh").onclick = refrescar;
$("zona-filtro").addEventListener("change", dibujarPlano);
$("buscar").addEventListener("input", dibujarPlano);
// Un único ciclo pendiente evita solicitudes y respuestas fuera de orden.
async function ciclo() {
  await refrescar();
  setTimeout(ciclo, 2000);
}
ciclo();
