// Modo estricto: ayuda a detectar errores comunes de JavaScript, como usar variables no declaradas.
"use strict";
// Atajo propio para buscar un elemento HTML por su id. No es jQuery: $("plano") busca id="plano".
const $ = (id) => document.getElementById(id);
// Respuesta del Mock con falla y auto.activo. null significa que todavía no tenemos un estado válido.
let simulador = null;
// Lista de puestos recibidos de la API. Cada objeto incluye puesto, zona, estado, reserva, placa y brazo.
let puestos = [];
// Indica si la última lectura del panel se completó correctamente.
let centralOnline = false;
// Indica si el servicio central informa que los sensores del Mock están conectados.
let mockOnline = false;
// Bloqueo de acciones mientras se procesa una orden. Esta variable NO cuenta vehículos ocupados.
let ocupado = false;
// Impide iniciar otro refresco mientras el anterior todavía está consultando los servicios.
let actualizando = false;
// Guarda los datos visibles serializados para evitar reconstruir el plano cuando nada cambió.
let firmaPlano = "";
// Hora local de la última consulta correcta al panel; permite avisar si los datos quedaron desactualizados.
let ultimaActualizacion = null;

// Timeout local al Dashboard: no modifica el cliente compartido con Portería.
// PETICIONES HTTP: async y await permiten esperar las API. GET consulta información y POST envía una orden.
async function solicitar(url, metodo = "GET") {
  // Este controlador permite cancelar la petición si el servicio demora demasiado.
  const control = new AbortController();
  // 10000 milisegundos son 10 segundos. Al vencer este plazo se cancela la petición.
  const timeout = setTimeout(() => control.abort(), 10000);
  try {
    // fetch realiza la petición. signal conecta la cancelación y no-store evita reutilizar la caché HTTP.
    const respuesta = await fetch(url, {
      method: metodo,
      signal: control.signal,
      cache: "no-store",
    });
    // Convertimos el cuerpo de la respuesta a un objeto JSON. Si no es JSON válido, obtenemos null.
    const datos = await respuesta.json().catch(() => null);
    // Un estado HTTP de error, como 503, genera una excepción y usa detail del backend si está disponible.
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
    // finally limpia el temporizador tanto si la petición funcionó como si falló.
    clearTimeout(timeout);
  }
}

// AVISO PRINCIPAL: escribe el mensaje y oculta el banner cuando el texto está vacío.
function aviso(texto) {
  $("banner").textContent = texto;
  $("banner").hidden = !texto;
}

// ACTUALIZACIÓN GENERAL: coordina las consultas del panel y del simulador.
async function refrescar() {
  // Si ya existe una consulta en curso, salimos para no acumular actualizaciones simultáneas.
  if (actualizando) return;
  actualizando = true;
  $("btn-refresh").disabled = true;
  try {
    // Promise.all espera ambas tareas, que se inician sin esperar una a la otra.
    await Promise.all([refrescarPanel(), refrescarSimulador()]);
  } finally {
    actualizando = false;
    $("btn-refresh").disabled = false;
    controles();
    dibujarPlano();
  }
}

// DATOS DEL PARQUEADERO: trae contadores y puestos, actualiza la pantalla y maneja fallos de comunicación.
async function refrescarPanel() {
  try {
    // res recibe el resumen y plano recibe la lista de puestos. Las dos API se consultan en paralelo.
    const [res, plano] = await Promise.all([
      solicitar("/api/panel/resumen"),
      solicitar("/api/panel/plano"),
    ]);
    if (
      // Validamos que el plano sea una lista y que los cinco contadores principales sean números finitos.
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
    // Relacionamos cada id del HTML con su contador recibido. textContent cambia únicamente el texto.
    for (const [id, valor] of Object.entries({
      "k-total": res.total,
      "k-ocup": res.ocupados,
      "k-libres": res.libres,
      "k-res": res.reservados,
      "k-desc": res.desconocidos,
    }))
      $(id).textContent = valor;
    // El backend ya calcula disponibles: puestos libres descontando los que tienen una reserva pendiente.
    $("disponibles").textContent =
      `${res.disponibles} disponibles para ingreso`;
    // Calculamos el porcentaje ocupado. Si total es cero, devolvemos cero para evitar una división inválida.
    const porcentaje = res.total
      ? Math.round((res.ocupados / res.total) * 100)
      : 0;
    $("ocupacion").value = porcentaje;
    $("ocupacion-texto").textContent =
      `${porcentaje}% de ocupación${res.desconocidos ? " · lectura parcial" : ""}`;
    // Utilidad existente de api.js: actualiza el texto y la apariencia del indicador de sensores.
    pintarEstadoMock($("estado-mock"), mockOnline);
    aviso(
      mockOnline
        ? ""
        : "Sin lectura de sensores. El servicio central marca los puestos sin lectura tras confirmar la desconexión. Las entradas están bloqueadas.",
    );
    // Guardamos la hora de esta consulta correcta, no la fecha física de cada sensor.
    ultimaActualizacion = new Date();
    $("actualizado").textContent =
      `Actualizado ${ultimaActualizacion.toLocaleTimeString("es-EC")}`;
    actualizarZonas();
  } catch (error) {
    centralOnline = false;
    // Si falla la consulta, conservamos los últimos puestos y contadores, pero avisamos que podrían estar desactualizados.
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

// ESTADO DEL MOCK: consulta si hay falla simulada y si los vehículos automáticos están activos.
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
    // aria-pressed comunica a las tecnologías de asistencia si este control está activado.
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

// Deshabilitamos los tres botones del simulador si hay una orden pendiente o no conocemos su estado.
function controles() {
  for (const id of ["btn-auto", "btn-falla", "btn-reset"])
    $(id).disabled = ocupado || !simulador;
}

// PISOS: la API conserva sus zonas; la presentación asigna un piso a cada sector ordenado.
function pisosDelPlano() {
  return [...new Set(puestos.map((p) => p.zona))].sort((a, b) =>
    a.localeCompare(b, "es", { numeric: true }),
  );
}

function nombrePiso(zona) {
  return `Piso ${pisosDelPlano().indexOf(zona) + 1}`;
}

// Conservamos la selección cuando llega una lectura nueva; cambiar el piso no modifica el backend.
function actualizarZonas() {
  const zonas = pisosDelPlano();
  const selector = $("zona-filtro");
  if (JSON.stringify(zonas) === selector.dataset.zonas) return;
  const previa = selector.value;
  selector.replaceChildren(
    new Option("Todos los pisos", ""),
    ...zonas.map((z) => new Option(`${nombrePiso(z)} · ${z}`, z)),
  );
  selector.value = zonas.includes(previa) ? previa : "";
  selector.dataset.zonas = JSON.stringify(zonas);
}

// CREACIÓN DE HTML: fabrica un elemento, asigna su clase CSS y agrega texto sin interpretarlo como HTML.
function nodo(tag, clase, texto) {
  const el = document.createElement(tag);
  if (clase) el.className = clase;
  if (texto !== undefined) el.textContent = texto;
  return el;
}

// BOTÓN DE PUESTO: conserva estados, reservas, brazos y acciones sobre los sensores reales del Mock.
function crearCelda(p, tabPuesto, bloqueado) {
  // Traducimos los datos al estado visual: un LIBRE con reserva aparece RESERVADO; otros estados desconocidos aparecen sin lectura.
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
  // Cada puesto es un botón real. La clase del estado permite que CSS cambie sus colores y apariencia.
  const c = nodo("button", `celda ${estado}`);
  c.type = "button";
  // dataset guarda datos en atributos HTML data-*. El evento de clic los usa para identificar el sensor.
  c.dataset.puesto = p.puesto;
  c.dataset.zona = p.zona;
  c.dataset.estado = p.estado;
  // 0 permite llegar con Tab. -1 permite enfocar con las flechas sin recorrer cientos de botones con Tab.
  c.tabIndex = p.puesto === tabPuesto ? 0 : -1;
  c.setAttribute(
    "aria-disabled",
    String(Boolean(bloqueado || estado === "DESCONOCIDO")),
  );
  const accion = p.estado === "OCUPADO" ? "liberar" : "ocupar";
  c.setAttribute(
    // Esta descripción incluye puesto, estado, placa, brazo y acción para lectores de pantalla.
    "aria-label",
    `${nombrePiso(p.zona)}, ${p.puesto}: ${nombres[estado]}${p.placa ? `, placa ${p.placa}` : ""}, brazo ${p.brazo_abierto ? "abierto" : "cerrado"}. ${bloqueado || estado === "DESCONOCIDO" ? "Cambio no disponible" : `Activar para ${accion} sensor`}.`,
  );
  c.title = c.getAttribute("aria-label");
  c.append(
    nodo("span", "numero", p.puesto.slice(p.puesto.lastIndexOf("-") + 1)),
  );
  // En ocupados creamos un vehículo dibujado con CSS; en los demás estados mostramos un símbolo.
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
      // Solo mostramos el estado recibido del brazo. La lógica para abrirlo o cerrarlo pertenece al backend.
      p.brazo_abierto ? "↗ Abierto" : "— Cerrado",
    ),
  );
  return c;
}

// Dibuja el resumen de pisos sin reconstruir sus botones durante las lecturas automáticas.
function pintarPisos() {
  const zonas = pisosDelPlano();
  const contenedor = $("pisos");
  if (contenedor.dataset.zonas !== JSON.stringify(zonas)) {
    contenedor.replaceChildren(
      ...zonas.map((z) => {
        const boton = nodo("button", "piso-acceso");
        boton.type = "button";
        boton.dataset.irPiso = z;
        boton.append(
          nodo("span", "piso-acceso-numero", String(zonas.indexOf(z) + 1)),
          nodo("strong", "piso-acceso-nombre", nombrePiso(z)),
          nodo("span", "piso-acceso-datos"),
        );
        return boton;
      }),
    );
    contenedor.dataset.zonas = JSON.stringify(zonas);
  }
  for (const boton of contenedor.children) {
    const zona = boton.dataset.irPiso;
    const lista = puestos.filter((p) => p.zona === zona);
    const libres = lista.filter(
      (p) => p.estado === "LIBRE" && !p.reservado,
    ).length;
    boton.querySelector(".piso-acceso-datos").textContent =
      `${libres} disponibles / ${lista.length} puestos`;
    boton.setAttribute("aria-pressed", String($("zona-filtro").value === zona));
    boton.setAttribute(
      "aria-label",
      `Ver ${nombrePiso(zona)}, sector ${zona}, ${libres} disponibles de ${lista.length}`,
    );
  }
}

// El elevador y las rampas son referencias del plano. Sus enlaces cambian la vista, no accionan equipos.
function irAlPiso(zona) {
  $("zona-filtro").value = zona;
  $("buscar").value = "";
  dibujarPlano();
  const titulo = $("plano").querySelector("h3");
  if (titulo) {
    titulo.tabIndex = -1;
    titulo.focus({ preventScroll: true });
  }
  $("plano").scrollIntoView({ block: "start", behavior: "instant" });
}

// Iconos vectoriales propios del plano: no requieren descargas ni interpretan datos de las API como HTML.
function iconoPlano(tipo) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  for (const [k, v] of Object.entries({
    viewBox: "0 0 48 48",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "2",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
  }))
    svg.setAttribute(k, v);
  const rutas = {
    elevador: [
      "M9 12h30v30H9z M24 12v30 M17 7l3-3 3 3 M28 4l3 3 3-3",
      "M17 21v12 M14 26h6 M29 21v12 M26 26h6",
    ],
    escalera: ["M6 39h9V29h9V19h9V9h9", "M7 25L29 3 M20 3h9v9"],
    rampa: ["M5 37h38 M7 33l33-20 M30 13h10v10", "M10 23l20-12"],
  };
  for (const d of rutas[tipo]) {
    const p = document.createElementNS(ns, "path");
    p.setAttribute("d", d);
    svg.append(p);
  }
  return svg;
}

function serviciosPiso(zona) {
  const zonas = pisosDelPlano();
  const indice = zonas.indexOf(zona);
  const servicios = nodo("aside", "servicios-piso");
  servicios.setAttribute("aria-label", `Conexiones de ${nombrePiso(zona)}`);
  const elevador = nodo("div", "nucleo-elevador");
  elevador.append(
    iconoPlano("elevador"),
    nodo("strong", "", "Elevador"),
    nodo("span", "", "Acceso peatonal"),
  );
  const destinos = nodo("div", "destinos-elevador");
  zonas
    .filter((z) => z !== zona)
    .forEach((z) => {
      const enlace = nodo("button", "enlace-piso", `Ver ${nombrePiso(z)}`);
      enlace.type = "button";
      enlace.dataset.irPiso = z;
      enlace.setAttribute(
        "aria-label",
        `Ver ${nombrePiso(z)}, conexión del elevador`,
      );
      destinos.append(enlace);
    });
  if (!destinos.children.length)
    destinos.append(nodo("span", "", "Nivel único"));
  elevador.append(destinos);
  const escalera = nodo("div", "nucleo-escalera");
  escalera.append(
    iconoPlano("escalera"),
    nodo("strong", "", "Escaleras"),
    nodo("span", "", "Ruta peatonal"),
  );
  const rampa = nodo("div", "nucleo-rampa");
  rampa.append(iconoPlano("rampa"), nodo("strong", "", "Rampa vehicular"));
  if (indice < zonas.length - 1) {
    const subir = nodo(
      "button",
      "enlace-piso",
      `↑ Ver ${nombrePiso(zonas[indice + 1])}`,
    );
    subir.type = "button";
    subir.dataset.irPiso = zonas[indice + 1];
    rampa.append(subir);
  }
  if (indice > 0) {
    const bajar = nodo(
      "button",
      "enlace-piso",
      `↓ Ver ${nombrePiso(zonas[indice - 1])}`,
    );
    bajar.type = "button";
    bajar.dataset.irPiso = zonas[indice - 1];
    rampa.append(bajar);
  }
  if (zonas.length === 1) rampa.append(nodo("span", "", "Entrada y salida"));
  servicios.append(elevador, escalera, rampa);
  return servicios;
}

function dibujarPlano() {
  pintarPisos();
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
  const firma = JSON.stringify([visibles, bloqueado, pisosDelPlano()]);
  if (firmaPlano === firma) return;
  firmaPlano = firma;
  const foco = document.activeElement?.dataset.puesto;
  const enlaceEnFoco = document.activeElement?.dataset.irPiso;
  const anteriores = new Map(
    [...$("plano").querySelectorAll('.celda[tabindex="0"]')].map((c) => [
      c.dataset.zona,
      c.dataset.puesto,
    ]),
  );
  const fragmento = document.createDocumentFragment();
  for (const zona of pisosDelPlano().filter((z) =>
    visibles.some((p) => p.zona === z),
  )) {
    const lista = visibles
      .filter((p) => p.zona === zona)
      .sort((a, b) =>
        a.puesto.localeCompare(b.puesto, "es", { numeric: true }),
      );
    const todos = puestos.filter((p) => p.zona === zona);
    const ocupados = todos.filter((p) => p.estado === "OCUPADO").length;
    const disponibles = todos.filter(
      (p) => p.estado === "LIBRE" && !p.reservado,
    ).length;
    const sinLectura = todos.filter(
      (p) => !["LIBRE", "OCUPADO"].includes(p.estado),
    ).length;
    const sec = nodo("section", "zona piso");
    sec.dataset.piso = zona;
    sec.setAttribute("aria-label", `${nombrePiso(zona)}, sector ${zona}`);
    const cab = nodo("div", "zona-cabecera");
    const identidad = nodo("div", "piso-identidad");
    const numero = nodo(
      "span",
      "piso-numero",
      `P${pisosDelPlano().indexOf(zona) + 1}`,
    );
    numero.setAttribute("aria-hidden", "true");
    const titulo = nodo("div", "");
    titulo.append(
      nodo("h3", "", nombrePiso(zona)),
      nodo("small", "", `Sector ${zona} · ${todos.length} puestos`),
    );
    identidad.append(numero, titulo);
    const datos = nodo("div", "piso-datos");
    datos.append(
      nodo("strong", "", `${disponibles} disponibles`),
      nodo(
        "small",
        "",
        `${ocupados} ocupados${sinLectura ? ` · ${sinLectura} sin lectura` : ""}`,
      ),
    );
    const barra = document.createElement("progress");
    barra.max = todos.length;
    barra.value = ocupados;
    barra.setAttribute("aria-label", `Ocupación de ${nombrePiso(zona)}`);
    datos.append(barra);
    cab.append(identidad, datos);
    const patio = nodo("div", "estacionamiento");
    const acceso = nodo("div", "acceso-piso");
    acceso.append(
      nodo("span", "", "↓ Entrada y circulación"),
      nodo("span", "", "Salida ↑"),
    );
    const interior = nodo("div", "piso-interior");
    const mapa = nodo("div", "mapa-circulacion");
    const alaIzquierda = nodo("div", "ala ala-izquierda");
    const alaDerecha = nodo("div", "ala ala-derecha");
    const tabPuesto = lista.some((p) => p.puesto === foco)
      ? foco
      : lista.some((p) => p.puesto === anteriores.get(zona))
        ? anteriores.get(zona)
        : lista[0].puesto;
    // Dos hileras de cinco puestos rodean un carril. La vía central conecta todos los módulos.
    for (let i = 0; i < lista.length; i += 10) {
      const modulo = nodo("div", "modulo-puestos");
      const superior = nodo("div", "fila-puestos");
      const inferior = nodo("div", "fila-puestos fila-inferior");
      lista
        .slice(i, i + 5)
        .forEach((p) => superior.append(crearCelda(p, tabPuesto, bloqueado)));
      lista
        .slice(i + 5, i + 10)
        .forEach((p) => inferior.append(crearCelda(p, tabPuesto, bloqueado)));
      const carril = nodo("div", "carril");
      carril.setAttribute("aria-hidden", "true");
      const izquierda = (i / 10) % 2 === 0;
      carril.append(
        nodo("span", "flecha-carril", izquierda ? "→" : "←"),
        nodo("span", "", "CIRCULACIÓN"),
        nodo("span", "flecha-carril", izquierda ? "→" : "←"),
      );
      modulo.append(superior, carril, inferior);
      const senda = nodo("div", "senda-peatonal");
      senda.setAttribute("aria-hidden", "true");
      senda.append(
        nodo("span", "cebra"),
        nodo("span", "", "Ruta peatonal"),
        nodo("span", "", "→"),
      );
      modulo.append(senda);
      (izquierda ? alaIzquierda : alaDerecha).append(modulo);
    }
    const via = nodo("div", "via-central");
    via.setAttribute("aria-hidden", "true");
    for (let i = 0; i < Math.max(2, Math.ceil(lista.length / 20)); i++)
      via.append(nodo("span", "", "↓"));
    mapa.append(alaIzquierda, via, alaDerecha);
    interior.append(mapa, serviciosPiso(zona));
    const recorrido = nodo("div", "recorrido-piso");
    recorrido.append(
      nodo("span", "", "→ Recorrido peatonal hacia elevador y escaleras"),
      nodo("span", "", "Conexión entre pisos ↗"),
    );
    patio.append(acceso, interior, recorrido);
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
  else if (enlaceEnFoco)
    [...$("plano").querySelectorAll("[data-ir-piso]")]
      .find((c) => c.dataset.irPiso === enlaceEnFoco)
      ?.focus({ preventScroll: true });
}

// Navegación espacial: las flechas siguen la posición real de los puestos, incluso entre carriles y en móvil.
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
  const ordenadas = [...celdas].sort((a, b) =>
    a.dataset.puesto.localeCompare(b.dataset.puesto, "es", { numeric: true }),
  );
  let siguiente;
  if (ev.key === "Home") siguiente = ordenadas[0];
  else if (ev.key === "End") siguiente = ordenadas[ordenadas.length - 1];
  else {
    const rect = celda.getBoundingClientRect();
    const horizontal = ["ArrowLeft", "ArrowRight"].includes(ev.key);
    const signo = ["ArrowRight", "ArrowDown"].includes(ev.key) ? 1 : -1;
    const opciones = celdas
      .filter((c) => c !== celda)
      .map((c) => {
        const r = c.getBoundingClientRect();
        const dx = r.left + r.width / 2 - rect.left - rect.width / 2;
        const dy = r.top + r.height / 2 - rect.top - rect.height / 2;
        const principal = (horizontal ? dx : dy) * signo;
        const lateral = Math.abs(horizontal ? dy : dx);
        return { c, principal, lateral };
      })
      .filter((o) => o.principal > 1);
    const alineadas = opciones.filter(
      (o) => o.lateral < (horizontal ? rect.height / 2 : rect.width / 2),
    );
    siguiente = (alineadas.length ? alineadas : opciones).sort(
      (a, b) => a.principal + a.lateral * 4 - (b.principal + b.lateral * 4),
    )[0]?.c;
  }
  if (siguiente) {
    celdas.forEach((c) => (c.tabIndex = -1));
    siguiente.tabIndex = 0;
    siguiente.focus();
  }
});

// ÓRDENES DEL SIMULADOR: bloquea acciones repetidas, envía POST, muestra éxito o error y refresca el panel.
async function ejecutar(url, mensaje) {
  if (ocupado) return;
  ocupado = true;
  controles();
  dibujarPlano();
  try {
    // POST solicita un cambio al Mock. La confirmación no implica que el servicio central ya haya sincronizado el plano.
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

// CLIC EN PUESTOS: un único manejador en el plano atiende también botones creados después de cada actualización.
$("plano").addEventListener("click", (ev) => {
  // closest encuentra el botón aunque se pulse su número, su icono o su texto interior.
  const enlacePiso = ev.target.closest("[data-ir-piso]");
  if (enlacePiso) {
    irAlPiso(enlacePiso.dataset.irPiso);
    return;
  }
  const c = ev.target.closest(".celda");
  // Además de informar el bloqueo con aria-disabled, impedimos ejecutar realmente la acción.
  if (!c || c.getAttribute("aria-disabled") === "true") return;
  const puesto = c.dataset.puesto;
  // Si el sensor está ocupado se libera; en caso contrario se ocupa.
  const accion = c.dataset.estado === "OCUPADO" ? "liberar" : "ocupar";
  ejecutar(
    // Codificamos el identificador para construir una URL válida del endpoint del sensor.
    `/mock/sensor/${encodeURIComponent(puesto)}/${accion}`,
    `Sensor ${puesto}: orden de ${accion} confirmada.`,
  );
});
// BOTÓN AUTOMÁTICO: el estado actual determina si enviamos iniciar o detener vehículos.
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
// BOTÓN DE FALLA: activa la caída del Mock o lo restablece si ya estaba en falla.
$("btn-falla").onclick = () =>
  simulador &&
  ejecutar(
    simulador.falla ? "/mock/falla/desactivar" : "/mock/falla/activar",
    simulador.falla ? "Mock restablecido." : "Caída del Mock activada.",
  );
// REINICIO: solicita reiniciar los sensores del Mock; no borra registros de parqueo de la base de datos.
$("btn-reset").onclick = () =>
  ejecutar("/mock/reiniciar", "Sensores reiniciados.");
// ACTUALIZACIÓN MANUAL: vuelve a consultar la información al pulsar Actualizar ahora.
$("btn-refresh").onclick = refrescar;
// Cambiar de zona vuelve a dibujar usando los puestos que ya tenemos en memoria.
$("zona-filtro").addEventListener("change", dibujarPlano);
$("pisos").addEventListener("click", (ev) => {
  const boton = ev.target.closest("[data-ir-piso]");
  if (boton) irAlPiso(boton.dataset.irPiso);
});
// La búsqueda se aplica mientras escribimos, sin consultar otro endpoint.
$("buscar").addEventListener("input", dibujarPlano);
// Un único ciclo pendiente evita solicitudes y respuestas fuera de orden.
// ACTUALIZACIÓN AUTOMÁTICA: primero esperamos el refresco y después programamos la próxima consulta.
async function ciclo() {
  await refrescar();
  // Esperamos 2 segundos después de terminar la consulta. La duración de la red también influye en el intervalo total.
  setTimeout(ciclo, 2000);
}
// Arrancamos el ciclo al cargar el archivo, después de que el HTML ya creó los elementos.
ciclo();
