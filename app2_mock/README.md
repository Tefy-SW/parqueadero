# App2 · Mock del Parqueadero Inteligente

App2 simula los sensores de ocupación y los brazos de cada puesto. AppWeb consulta las lecturas y envía órdenes a los brazos. El Dashboard muestra los datos sincronizados por AppWeb y llama a App2 para operar el simulador.

## Arquitectura interna

| Archivo | Responsabilidad |
|---|---|
| `main.py` | Configura FastAPI, expone los endpoints y gestiona el inicio y cierre de la tarea automática. |
| `simulador.py` | Administra el inventario, los brazos, las transiciones y el historial. |
| `escenarios.py` | Define los perfiles y decide cuándo aplicar una falla de lectura. |
| `tests/` | Verifica los contratos HTTP, los perfiles, el historial, la concurrencia y el timeout con Uvicorn sobre TCP. |

Cada proceso tiene una sola tarea automática. Los controles la despiertan para reprogramar o cancelar la espera de un ciclo. Las lecturas devuelven copias del inventario después de cada actualización completa. Los retrasos se esperan de forma asíncrona y dejan disponible el bucle para las demás solicitudes.

## Requisitos e instalación

Se requiere Python 3.12 o superior para la ejecución local. Estos comandos de PowerShell se ejecutan desde la raíz del repositorio.

```powershell
python -m venv .\app2_mock\.venv
.\app2_mock\.venv\Scripts\python.exe -m pip install -r .\app2_mock\requirements.txt
.\app2_mock\.venv\Scripts\python.exe -B -m uvicorn app2_mock.main:app --host 127.0.0.1 --port 8002
```

Desde `app2_mock/` también se puede iniciar con `python -m uvicorn main:app --host 127.0.0.1 --port 8002` si las dependencias están instaladas en el intérprete activo.

| URL local | Uso |
|---|---|
| `http://127.0.0.1:8002/mock/docs` | Swagger UI |
| `http://127.0.0.1:8002/mock/openapi.json` | Esquema OpenAPI |
| `http://127.0.0.1:8002/health` | Salud del proceso |

## Docker

Para probar App2 por separado, desde la raíz y con el puerto local `8002` libre, ejecutar lo siguiente. `Ctrl+C` detiene este contenedor de prueba.

```powershell
docker build -t parqueadero-app2-local ./app2_mock
docker run --rm --pull never -p 127.0.0.1:8002:8002 parqueadero-app2-local
```

En un entorno de integración propio, `docker compose up --build` carga el stack del repositorio. AppWeb llama al servicio interno `http://app2_mock:8002`. El gateway publica las rutas `/mock/` en `http://localhost:8080/mock/` y sirve el Dashboard en `http://localhost:8080/dashboard.html`. La ruta `/health` de App2 se consulta directamente en `8002`.

### Demostración integrada y aislada en Docker Desktop

En la máquina de validación, estas instrucciones de PowerShell reutilizan las imágenes locales construidas para el rol 6. El nombre del proyecto es propio de la sesión, PostgreSQL usa almacenamiento temporal en memoria y Docker elige los puertos locales.

```powershell
$rol6Proyecto = "parqueadero-rol6-demo-$PID"
$rol6Compose = @('--context', 'desktop-linux', 'compose', '-p', $rol6Proyecto, '-f', 'docker-compose.yml', '-f', '-')
$rol6Config = @'
services:
  db:
    volumes: !reset []
    tmpfs:
      - /var/lib/postgresql/data
  app2_mock:
    image: parqueadero-rol6-validacion-app2:local
    ports: !override
      - "127.0.0.1::8002"
  app1_pagos:
    image: parqueadero-rol6-validacion-app1:local
    ports: !reset []
  appweb:
    image: parqueadero-rol6-validacion-appweb:local
  gateway:
    ports: !override
      - "127.0.0.1::80"
'@
$rol6Config | docker @rol6Compose up -d --no-build --pull never --wait
$rol6Direccion = $rol6Config | docker @rol6Compose port gateway 80
$rol6Base = "http://$($rol6Direccion.Trim())"
$rol6Mock = "$rol6Base/mock"
Start-Process "$rol6Mock/docs"
Start-Process "$rol6Base/dashboard.html"
```

En la misma sesión puedes activar hora pico, llenar el parqueadero y consultar el historial. El Dashboard se actualiza después de la siguiente sincronización de AppWeb. Hacer clic en un puesto ocupado cambia su sensor a `LIBRE`.

```powershell
Invoke-RestMethod "$rol6Mock/escenarios"
Invoke-RestMethod -Method Post "$rol6Mock/escenarios/hora-pico"
Invoke-RestMethod -Method Post "$rol6Mock/escenarios/parqueadero-lleno"
# Hacer clic en S1-001 desde el Dashboard después de ver todos los puestos ocupados.
Invoke-RestMethod "$rol6Mock/historial?puesto=S1-001&limit=5"
Invoke-RestMethod -Method Post "$rol6Mock/escenarios/respuesta-lenta"
curl.exe --max-time 2 -i "$rol6Mock/sensores"
Invoke-RestMethod -Method Post "$rol6Mock/escenarios/normal"
```

Al terminar, retirar el proyecto de demostración desde la misma sesión.

```powershell
$rol6Config | docker @rol6Compose down --volumes
```

## Configuración

| Variable | Predeterminado | Efecto |
|---|---|---|
| `TOTAL_ESPACIOS` | `200` | Cantidad de puestos. Acepta enteros desde `0`. |
| `ZONAS` | `S1,S2,S3` | Nombres únicos separados por comas. Los puestos sobrantes se reparten entre las primeras zonas y sus IDs tienen el formato `S1-001`. |
| `INICIAL_OCUPADOS` | `30` | Ocupación inicial y valor predeterminado de `/mock/reiniciar`. Acepta enteros desde `0` y la ocupación efectiva se limita a la capacidad. |
| `HISTORIAL_MAX_EVENTOS` | `10000` | Máximo de eventos guardados por proceso. Acepta enteros positivos. |

Para verificar otra capacidad de forma independiente, configurar el entorno antes de iniciar Uvicorn o pasar `-e TOTAL_ESPACIOS=500` a `docker run`. App2 y el inventario de AppWeb deben coincidir en capacidad, zonas e identificadores para una demo integrada.

## API

| Método y ruta | Respuesta o efecto |
|---|---|
| `GET /mock/sensores?zona=S1` | Lista de sensores. `zona` es opcional y la coincidencia es exacta. |
| `GET /mock/sensor/{puesto}/estado` | Sensor con `puesto`, `zona`, `estado` y `actualizado`. |
| `POST /mock/sensor/{puesto}/ocupar` | Cambia a `OCUPADO` y devuelve el sensor. |
| `POST /mock/sensor/{puesto}/liberar` | Cambia a `LIBRE` y devuelve el sensor. |
| `GET /mock/brazo/{puesto}/estado` | Devuelve `puesto` y `estado_brazo`. |
| `POST /mock/brazo/{puesto}/abrir` | Confirma `ABIERTO` para el puesto. |
| `POST /mock/brazo/{puesto}/cerrar` | Confirma `CERRADO` para el puesto. |
| `GET /mock/simulador` | Devuelve `falla`, `auto` y `total`. |
| `POST /mock/auto/iniciar?intervalo=2&prob_entrada=0.55` | Activa la simulación manualmente. El intervalo mínimo es `0.2` s y la probabilidad se acota a `[0, 1]`. |
| `POST /mock/auto/detener` | Detiene los ciclos automáticos. |
| `POST /mock/falla/activar` | Activa la caída total. |
| `POST /mock/falla/desactivar` | Recupera la caída total. |
| `POST /mock/reiniciar?ocupados=30` | Reasigna al azar la ocupación, cierra los brazos y devuelve `total` y el valor solicitado en `ocupados`. `ocupados` es opcional y se valida como entero no negativo. |
| `GET /mock/escenarios` | Devuelve `activo` y `disponibles`. |
| `POST /mock/escenarios/{nombre}` | Aplica el perfil en una solicitud. Devuelve `activo`, `total`, `ocupados` y `auto`. |
| `GET /mock/historial?puesto=S1-001&limit=10` | Devuelve transiciones recientes. Ambos filtros son opcionales. |
| `GET /health` | Devuelve `servicio`, `estado` y `falla_simulada`. |

Las rutas por puesto responden `404` para un ID inexistente en operación normal. La caída total devuelve `503` en las rutas de sensores y brazos, incluidas las operaciones manuales. Los controles, el historial, Swagger y la salud siguen accesibles. Una falla selectiva solo afecta a las dos rutas GET de sensores.

```powershell
$mock = 'http://127.0.0.1:8002/mock'
Invoke-RestMethod -Method Post "$mock/escenarios/parqueadero-lleno"
Invoke-RestMethod -Method Get "$mock/sensor/S1-001/estado"
Invoke-RestMethod -Method Post "$mock/brazo/S1-001/abrir"
Invoke-RestMethod -Method Get "$mock/historial?puesto=S1-001&limit=5"
```

Ejemplo de confirmación de un brazo.

```json
{"puesto":"S1-001","estado_brazo":"ABIERTO"}
```

## Escenarios

| Nombre | Comportamiento |
|---|---|
| `hora-pico` | Fija el 85 % de ocupación inicial, redondeado hacia abajo. Inicia ciclos de 1 segundo con probabilidad de entrada de `0.8`. Con 200 puestos comienza en 170 ocupados y con 500 comienza en 425. |
| `parqueadero-lleno` | Detiene la simulación automática y ocupa todos los puestos. La acción manual de liberar sigue disponible. |
| `respuesta-lenta` | Introduce una espera asíncrona de 3 segundos en cada lectura individual o de inventario. El cliente de AppWeb tiene un timeout predeterminado de 2 segundos. |
| `errores-intermitentes` | Devuelve `503` en la tercera lectura de cada grupo de tres. Las dos rutas de lectura comparten el contador, que vuelve a cero al activar el perfil. |
| `respuesta-invalida` | Devuelve `200` y `Content-Type: application/json` con un cuerpo deliberadamente incompleto. El inventario se conserva. |
| `normal` | Quita el perfil selectivo, conserva la ocupación visible y detiene la simulación si fue iniciada por `hora-pico`. Una simulación iniciada con `/mock/auto/iniciar` se controla desde los endpoints de auto. |

La caída total tiene prioridad y se controla por separado. Si está activa, `/mock/escenarios/normal` quita el perfil selectivo y `/mock/falla/desactivar` restablece las lecturas. Un reinicio lógico reasigna la ocupación y conserva el perfil seleccionado, los controles de auto, la bandera de caída y el historial. Los perfiles de ocupación actúan únicamente sobre los sensores.

## Historial de sensores

Se registra cada transición real con los estados anterior y nuevo, el puesto, la zona, la fecha UTC y el origen `manual`, `automatico`, `escenario` o `reinicio`. La ocupación inicial establece la línea de base. Los eventos se devuelven del más reciente al más antiguo. El límite predeterminado es `100` y debe ser un entero positivo. Un puesto conocido sin eventos devuelve `[]`. Un puesto inexistente devuelve `404`. Los parámetros inválidos devuelven `422`.

```json
[
  {
    "puesto": "S1-001",
    "zona": "S1",
    "estado_anterior": "OCUPADO",
    "estado_nuevo": "LIBRE",
    "fecha": "2026-12-15T18:30:00+00:00",
    "origen": "manual"
  }
]
```

## Pruebas

Desde la raíz del repositorio, instalar las dependencias de pruebas y ejecutar pytest. La prueba HTTP abre un puerto local efímero y verifica que el cliente con timeout de 2 segundos abandona una lectura lenta mientras se pueden enviar peticiones de control.

```powershell
.\app2_mock\.venv\Scripts\python.exe -m pip install -r .\app2_mock\requirements-dev.txt
.\app2_mock\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider app2_mock/tests
```

## Demostración desde Swagger

1. Abrir `/mock/docs`, consultar `GET /mock/escenarios` y ejecutar `POST /mock/escenarios/{nombre}` con `hora-pico`. La respuesta muestra la ocupación inicial y los parámetros de auto.
2. Activar `parqueadero-lleno`. Consultar `GET /mock/sensores` o, con el stack integrado, esperar la siguiente sincronización y revisar los contadores del Dashboard.
3. Liberar un puesto con `POST /mock/sensor/{puesto}/liberar`. Consultar `GET /mock/historial` con `puesto` y `limit=5` para ver la liberación y la transición previa, si el puesto cambió al activar el escenario.
4. Activar `errores-intermitentes` y ejecutar tres lecturas. En la tercera se obtiene `503`. Activar `respuesta-invalida` para ver el `200` con cuerpo incompleto.
5. Activar `respuesta-lenta`. En otra pestaña de Swagger consultar `GET /mock/escenarios` mientras se espera una lectura de sensores. Seleccionar `normal` y comprobar la recuperación con otra lectura.
6. Para demostrar la prioridad de la caída total, usar `POST /mock/falla/activar`, consultar sensores y luego ejecutar `POST /mock/falla/desactivar`.

## Limitaciones

- El historial y el inventario viven en memoria. Al reiniciar el proceso se pierde el historial, se vuelve a sembrar la ocupación y se inicia en `normal`.
- Ejecutar App2 con un solo proceso Uvicorn por instancia del simulador. Distintas réplicas tienen inventarios, actuadores e historiales independientes.
- Las lecturas simuladas de App2 describen ocupación. Las reservas, las placas y los cobros se gestionan en AppWeb y App1. El Dashboard refleja el estado cuando termina la sincronización y se refresca la pantalla.
- Una falla intermitente aislada puede dejar el indicador de AppWeb en línea, porque una lectura válida reinicia el contador de fallos.
