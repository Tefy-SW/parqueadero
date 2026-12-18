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

// SELECTOR DE ZONAS: obtiene las zonas de los puestos y conserva la selección si todavía existe.
function actualizarZonas() {
  // map extrae las zonas; Set elimina repetidas; ... crea una lista y sort la ordena.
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

// CREACIÓN DE HTML: fabrica un elemento, asigna su clase CSS y agrega texto sin interpretarlo como HTML.
function nodo(tag, clase, texto) {
  const el = document.createElement(tag);
  if (clase) el.className = clase;
  if (texto !== undefined) el.textContent = texto;
  return el;
}

// PLANO: filtra puestos, los agrupa por zona y crea los botones, vehículos, estados y carriles.
function dibujarPlano() {
  const filtro = $("zona-filtro").value;
  // Quitamos espacios de los extremos y pasamos a minúsculas para buscar sin distinguir mayúsculas.
  const buscar = $("buscar").value.trim().toLocaleLowerCase();
  // filter conserva solo los puestos que cumplen la zona seleccionada y la búsqueda por puesto o placa.
  const visibles = puestos.filter(
    (p) =>
      (!filtro || p.zona === filtro) &&
      `${p.puesto} ${p.placa || ""}`.toLocaleLowerCase().includes(buscar),
  );
  $("resultado").textContent =
    `${visibles.length} de ${puestos.length} puestos`;
  // No permitimos cambiar sensores si hay una orden pendiente, problemas de conexión o una falla del Mock.
  const bloqueado =
    ocupado || !centralOnline || !mockOnline || !simulador || simulador.falla;
  // La firma representa datos y bloqueo. Si es igual a la anterior, el plano no necesita reconstruirse.
  const firma = JSON.stringify([visibles, bloqueado]);
  if (firmaPlano === firma) return;
  firmaPlano = firma;
  // Guardamos qué puesto tiene el foco para no perder la posición del teclado durante una actualización.
  const foco = document.activeElement?.dataset.puesto;
  const anteriores = new Map(
    [...$("plano").querySelectorAll('.celda[tabindex="0"]')].map((c) => [
      c.dataset.zona,
      c.dataset.puesto,
    ]),
  );
  // Agrupamos los nuevos elementos en memoria antes de insertarlos juntos en la página.
  const fragmento = document.createDocumentFragment();
  // Recorremos una vez cada zona visible y construimos su sección.
  for (const zona of [...new Set(visibles.map((p) => p.zona))].sort()) {
    const lista = visibles
      .filter((p) => p.zona === zona)
      .sort((a, b) =>
        // Ordenamos los identificadores teniendo en cuenta los números, para mantener el orden de los puestos.
        a.puesto.localeCompare(b.puesto, "es", { numeric: true }),
      );
    const todos = puestos.filter((p) => p.zona === zona);
    const nOcupados = todos.filter((p) => p.estado === "OCUPADO").length;
    // En el encabezado de cada zona contamos los LIBRE que no están reservados.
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
    // Elegimos un único puesto al que se entra con Tab por zona: priorizamos el que tenía foco.
    const tabPuesto = lista.some((p) => p.puesto === foco)
      ? foco
      : lista.some((p) => p.puesto === anteriores.get(zona))
        ? anteriores.get(zona)
        : lista[0].puesto;
    // Creamos bloques de hasta 20 puestos y un carril por bloque. CSS decide cuántas columnas se ven.
    for (let i = 0; i < lista.length; i += 20) {
      const fila = nodo("div", "fila-puestos");
      lista.slice(i, i + 20).forEach((p) => {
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
        c.dataset.zona = zona;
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
          `${p.puesto}: ${nombres[estado]}${p.placa ? `, placa ${p.placa}` : ""}, brazo ${p.brazo_abierto ? "abierto" : "cerrado"}. ${bloqueado || estado === "DESCONOCIDO" ? "Cambio no disponible" : `Activar para ${accion} sensor`}.`,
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
        fila.append(c);
      });
      patio.append(fila);
      // El carril es señalización visual y se oculta a lectores de pantalla con aria-hidden.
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
  // Si no hay resultados, explicamos si no hubo coincidencias, faltan puestos o todavía no hay conexión.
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
  // Sustituimos el contenido anterior por el nuevo plano completo.
  $("plano").replaceChildren(fragmento);
  if (foco)
    [...$("plano").querySelectorAll(".celda")]
      .find((c) => c.dataset.puesto === foco)
      // Restauramos el foco sin desplazar la pantalla automáticamente.
      ?.focus({ preventScroll: true });
}

// TECLADO: capturamos flechas, Home y End para recorrer los puestos de la zona.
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
  // Evitamos que esas teclas desplacen la página mientras las usamos para navegar entre puestos.
  ev.preventDefault();
  const celdas = [...celda.closest(".zona").querySelectorAll(".celda")];
  // Leemos las columnas reales de CSS para que arriba y abajo funcionen también en celulares.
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
  // Limitamos el destino al primer y último puesto para no acceder a un índice inexistente.
  const siguiente = celdas[Math.max(0, Math.min(celdas.length - 1, destino))];
  celda.tabIndex = -1;
  siguiente.tabIndex = 0;
  siguiente.focus();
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
