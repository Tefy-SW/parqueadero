# Integrante 5 · Brazo y sincronización

El módulo autoriza la apertura, conserva la última confirmación del actuador y cierra la barrera por sensor, timeout u orden manual. PostgreSQL conserva las operaciones y App2 representa los sensores y el actuador. AppWeb comunica la decisión a portería mediante las rutas existentes.

## Punto de partida y alcance

La rama `feature/brazo-sync` estaba limpia. Compose tenía los cinco servicios en ejecución. La versión inicial aceptaba cualquier JSON en un HTTP exitoso para marcar el Mock disponible. El cierre persistía sin comprobar el estado devuelto. Un lote parcial conservaba estados antiguos y dos réplicas podían leer el mismo inventario y emitir eventos simultáneamente.

| Archivo | Responsabilidad |
|---|---|
| `appweb/app/services/mock_client.py` | Valida el cuerpo y el puesto de cada respuesta. Comprueba estado, zona y fecha con huso horario de los sensores. Clasifica fallos de transporte, servidor y contrato. Protege contadores y fecha de éxito con un lock de proceso. |
| `appweb/app/services/brazo.py` | Serializa órdenes por puesto, confirma movimientos, compensa aperturas ambiguas y guarda solicitudes de cierre pendientes. |
| `appweb/app/services/sincronizacion.py` | Elige un lector, aplica muestras, publica transiciones y reconcilia actuadores al asumir el liderazgo o recuperar el inventario. |
| `appweb/app/routers/brazo.py` | Conserva las rutas y el campo `mensaje`. Valida identificadores positivos y límites entre 1 y 200. |
| `appweb/tests/test_mock_client.py` | Contrato HTTP, transporte, intermitencia y contador concurrente. |
| `appweb/tests/test_brazo.py` | Integración local de rutas, servicio, registros y transacciones con SQLite y MockTransport. |
| `appweb/tests/test_sincronizacion.py` | Lotes parciales, recuperación, cancelación y flujo HTTP con App2 real. |
| `appweb/tests/test_concurrencia_brazo.py` | Sesiones PostgreSQL independientes y relevo entre procesos. |
| `docs/INTEGRANTE_5_BRAZO_SYNC.md` | Entrega individual y reproducción. |

## Apertura y cierre

```mermaid
flowchart TD
    A[Solicitud] --> L[Bloquear fila del puesto]
    L --> V{Motivo válido y brazo disponible}
    V -->|No| D[Rollback y evento de denegación]
    V -->|Entrada| S{Sensor confirma LIBRE}
    S -->|No| D
    S -->|Sí| P[POST abrir]
    V -->|Salida o manual| P
    P -->|ABIERTO del puesto correcto| E[Commit de apertura y evento]
    P -->|Respuesta ambigua| G[GET estado del brazo]
    G -->|CERRADO| D
    G -->|ABIERTO o sin lectura| C[Intentar cierre compensatorio]
    C -->|Sin confirmar| F[Rollback de entrada y registrar pendiente]
    C -->|Confirmado| D
    E --> T[Sensor objetivo, timeout o cierre manual]
    T --> H[POST cerrar]
    H -->|CERRADO confirmado por POST o GET| B[Commit de cierre]
    H -->|Sin confirmar| R[Conservar estado y registrar cierre pendiente]
    R --> T
```

`registrar_entrada` agrega y hace flush de la reserva. La confirmación del brazo guarda la reserva, el estado y el evento en una transacción. La denegación revierte la reserva antes de auditar. `registrar_salida` confirma el pago antes de invocar el brazo. Una apertura fallida conserva el costo, la referencia y la fecha de salida.

Una segunda apertura sobre un brazo abierto o con cierre pendiente recibe 409. La lectura de estado tras un POST ambiguo sirve para llevar el brazo a una condición confirmada de cierre. La respuesta a esa apertura sigue siendo de denegación. Un cierre fallido devuelve 503 al operador. El sincronizador encuentra `CIERRE_PENDIENTE` mediante la última acción física de cada puesto, incluso cuando el último booleano confirmado era falso. Las denegaciones individuales quedan auditadas. Los reintentos de un mismo cierre comparten el evento pendiente.

## Caída y recuperación

```mermaid
flowchart TD
    A[Líder lee inventario] -->|Lote válido| B[Actualizar estados y procesar cierres]
    A -->|Lote parcial| C[Aplicar filas fiables y marcar ausentes o ambiguas DESCONOCIDO]
    A -->|Sin inventario| D[Contar lecturas fallidas consecutivas]
    C --> D
    D -->|Umbral| E[Persistir MOCK_DESCONECTADO una vez]
    E --> F[Nuevo lote completo]
    F --> G[Persistir MOCK_RECUPERADO]
    G --> H[Consultar actuadores, compensar aperturas huérfanas y reintentar cierres]
    H --> A
```

Un lote totalmente ilegible vuelve desconocidos todos los puestos al alcanzar el umbral. Un lote parcial conserva las filas fiables incluso si acumula fallos. Un HTTP 4xx rechaza la petición individual y no restablece la salud del cliente. El lector contabiliza por separado los fallos del inventario para que un comando manual exitoso no oculte una caída de la sincronización. Tras una lectura fallida se permiten reintentos y cierres por tiempo. Sólo una lectura fiable puede justificar un cierre por ocupación o liberación.

## Concurrencia y réplicas

- PostgreSQL serializa las órdenes con `SELECT ... FOR UPDATE` sobre el espacio. El servicio recarga la fila después de obtener el bloqueo. Lo conserva durante el intercambio con el actuador y la escritura del resultado. El sincronizador vuelve a comprobar el puesto inmediatamente antes de cerrar y compara el inicio de la muestra con la hora de apertura.
- Cada réplica con `RUN_SYNC=true` intenta obtener el advisory lock de sesión `0x4252415A`. El líder usa una conexión física dedicada para el lock y las sesiones ORM de sus ciclos. Las transacciones pueden confirmar cada cierre sin liberar el liderazgo. Al terminar, invalida esa conexión para que PostgreSQL libere el lock. Ante pérdida del proceso, otra réplica lo obtiene cuando PostgreSQL detecta el fin de la sesión. La cancelación señala al hilo, espera su salida y libera la conexión.
- La primera vuelta completa del líder revisa físicamente todos los puestos, incluidos aquellos cuyo último booleano es falso. Un fallo de lectura durante el barrido vuelve a programarlo. El costo incluye hasta una consulta HTTP por puesto más las órdenes de cierre correspondientes. El ciclo ordinario selecciona abiertos y pendientes.
- SQLite permite desarrollo local con un solo proceso. El lock local evita lectores duplicados dentro del proceso. Las garantías entre contenedores y sobre escrituras simultáneas corresponden a PostgreSQL.

## Parámetros y operación

| Parámetro | Valor probado | Efecto de ajuste |
|---|---|---|
| SYNC_INTERVAL | 2 s | Pausa posterior al trabajo de cada ciclo y entre intentos de liderazgo. Reducirla aumenta tráfico y reduce el tiempo habitual de detección. |
| MOCK_TIMEOUT | 2 s | Límite de espera de transporte por fase HTTP. Subirlo tolera un Mock lento y puede prolongar el bloqueo del puesto. |
| MOCK_FALLOS_MAX | 3 | Fallos consecutivos antes de declarar desconexión. Un valor menor acelera el aviso ante fallos transitorios. |
| BRAZO_TIMEOUT | 30 s | Edad mínima para cierre por tiempo. Se comprueba en el siguiente ciclo. La duración física depende de la disponibilidad del actuador. |
| RUN_SYNC | true | Habilita la candidatura al liderazgo. Para relevo automático se necesitan al menos dos candidatas. |

Como punto de partida, conservar los valores probados. Si la red tarda más que el timeout normal, medir la latencia de App2 antes de aumentarlo. El tiempo de recuperación incluye espera del ciclo, duración de las peticiones y carga de PostgreSQL.

## Validación y reproducción

La ejecución final con Python 3.12 y PostgreSQL 16 obtuvo **40 aprobadas, 0 fallidas y 0 omitidas** en 16,03 s (39 pruebas originales y una regresión por cierre vencido durante un fallo de lectura del actuador). Hubo un aviso de deprecación de Starlette por la integración de TestClient con httpx.

| Grupo | Aprobadas | Evidencia |
|---|---:|---|
| Tarifas y migraciones existentes | 5 | Tarifas, migración repetible y conservación de datos |
| Cliente HTTP | 11 | Contrato, fallos consecutivos, recuperación y 48 fallos concurrentes |
| Brazo y registros con SQLite | 14 | Aperturas, denegaciones, cierre ambiguo, compensación, timeout con reloj controlado y pago persistente |
| Sincronización local | 4 | Muestra parcial, desconexión, reconciliación y cancelación |
| Concurrencia PostgreSQL | 5 | Dos entradas con resultado 200 interno y 409, una reserva y una orden física. Dos aperturas con una sola aceptada. Apertura y cierre serializados. Muestra anterior a la entrada. Exclusión y relevo al terminar el líder. |
| HTTP con AppWeb, PostgreSQL y App2 reales aislados | 1 | 200 sensores, apertura manual, caída por endpoint, cierre 503, DESCONOCIDO, recuperación, cierre pendiente y ciclo de entrada y salida |

El 200 interno anterior es el marcador de éxito de la prueba que invoca la función Python. El endpoint real de entrada respondió 201. En otra comprobación con tiempo real, abrimos manualmente S1-001. A los 33 s, el actuador reportó CERRADO y el evento más reciente fue `CERRAR — timeout de 30s`.

La comprobación del gateway del proyecto devolvió salud `ok`, `mock_online=true`, 170 sensores libres y 30 ocupados. Los cinco servicios quedaron activos y PostgreSQL saludable. `compileall` y `git diff --check` finalizaron correctamente. El repositorio y la imagen de AppWeb carecen de un linter configurado.

Desde PowerShell, en la raíz del repositorio y con los servicios del proyecto activos, estos comandos reproducen la ejecución completa. La red y los nombres de imagen corresponden al proyecto Compose `parqueadero`. Los tres nombres de contenedor QA deben estar disponibles. PostgreSQL QA usa memoria temporal y dos bases separadas para aislar el liderazgo de las pruebas concurrentes del liderazgo de la prueba HTTP.

```powershell
docker compose ps
docker compose build appweb
$claveQA = [guid]::NewGuid().ToString("N")
$baseQA = "postgresql+psycopg2://qa:${claveQA}@brazo-pg-qa-615"
docker run --rm -d --name brazo-pg-qa-615 --network parqueadero_default --tmpfs /var/lib/postgresql/data -e POSTGRES_DB=brazo_test -e POSTGRES_USER=qa -e "POSTGRES_PASSWORD=$claveQA" postgres:16-alpine
do { Start-Sleep -Seconds 1; docker exec brazo-pg-qa-615 pg_isready -h 127.0.0.1 -U qa } until ($LASTEXITCODE -eq 0)
docker exec brazo-pg-qa-615 createdb -U qa concurrencia_test
docker run --rm -d --name brazo-mock-qa --network parqueadero_default parqueadero-app2_mock
docker run --rm -d --name brazo-app-qa --network parqueadero_default -e "DATABASE_URL=$baseQA/brazo_test" -e MOCK_URL=http://brazo-mock-qa:8002 parqueadero-appweb
docker compose run --rm -T --no-deps -e "DATABASE_URL=$baseQA/concurrencia_test" -e "BRAZO_TEST_POSTGRES_URL=$baseQA/concurrencia_test" -e BRAZO_E2E_AISLADO=1 appweb python -m pytest -q
docker stop brazo-app-qa brazo-mock-qa brazo-pg-qa-615
docker compose up -d --no-deps appweb
docker compose exec -T appweb python -m compileall -q app tests
Invoke-RestMethod http://localhost:8080/api/health
git diff --check
```

Para ejecutar sólo las pruebas locales, usar `docker compose run --rm -T --no-deps -e DATABASE_URL=sqlite:// appweb python -m pytest -q`. Las cinco pruebas PostgreSQL y la prueba HTTP aislada se omiten en ese modo.

## Límites y coordinación para integrar

- **Integrante 1, operación y salud.** `mock.online` y `ultimo_ok` son locales al proceso. Una réplica pasiva puede devolver otra salud en `/api/health` y en el panel. Coordinar la lectura del último evento global de conectividad y un heartbeat persistente del líder con caducidad. En `main.py`, esperar la tarea de sincronización después de cancelarla en el cierre del lifespan. El bucle ya permite esperar esa limpieza. Coordinar también la ejecución única de migración y seed antes de escalar sobre una base nueva.
- **Integrantes 2 y 3, integridad de registros.** La selección explícita de puesto bloquea la fila y comprueba reservas en `registros.py`. La comprobación previa de placa puede competir entre puestos distintos. Proponer índices únicos parciales en placa y espacio para registros activos, y manejo de `IntegrityError` como 409. Coordinar también bloqueo de la fila de registro al iniciar una salida y una clave de idempotencia de cobro con el integrante 4.
- **Integrantes 2 y 6, estado físico.** El booleano guarda la última confirmación. Durante una desconexión el brazo puede haberse movido. Los eventos pendientes sobreviven al reinicio. Ante pérdida simultánea de PostgreSQL y App2, o caída de un trabajador justo entre el POST y el commit, puede faltar el evento. El barrido de liderazgo o recuperación permite detectar aperturas huérfanas. No hay atomicidad distribuida entre el POST y el commit ni plazo físico garantizado de cierre. Coordinar una intención durable con identificador de orden antes del POST, deduplicación en App2 y estado de confirmación separado en el modelo. Para históricos grandes, evaluar con el integrante 2 un índice de eventos por espacio e id.
- **Integrantes 3 y 6, identidad del actuador.** Un cambio administrativo de `mock_sensor_id` mientras existe una apertura o cierre pendiente puede separar al puesto de su actuador. Coordinar en `routers/espacios.py` el rechazo de cambios o eliminación mientras la barrera tenga una operación pendiente. Las órdenes directas a App2 eluden la serialización de AppWeb.
- **Integrante 7.** La autorización de portería para apertura manual depende de la futura integración de autenticación y roles.

Para integrar, revisar los nueve archivos de esta entrega y los cambios de contrato de error (409 ante apertura en curso, 422 ante límites o IDs inválidos). Ejecutar la suite con PostgreSQL sobre la rama de integración propuesta, reconstruir sólo AppWeb y verificar salud y eventos desde el gateway. Las rutas del Mock, el campo `mensaje`, las firmas de brazo y las migraciones existentes son compatibles con esta entrega.
