# Parqueadero Inteligente

Aplicacion distribuida: Gateway (nginx) -> AppWeb (FastAPI) -> PostgreSQL, con App1 (pagos) y App2 (Mock simulador de sensores y brazos).
Hardware en esta fase: **sin sensores fisicos** (los simula el Mock) y **brazos automaticos** (simulados en el Mock, con apertura/cierre automaticos).

## Arranque
```bash
docker compose up --build
```
| URL | Que es |
|---|---|
| http://localhost:8080/ | Porteria |
| http://localhost:8080/dashboard.html | Plano y contadores + simulador |
| http://localhost:8080/api/docs | API de AppWeb (Swagger) |
| http://localhost:8080/mock/docs | API del Mock (Swagger) |

Por defecto: 200 puestos en 3 zonas (S1, S2, S3), 30 ocupados al inicio. Para el panel "P 500" cambie `TOTAL_ESPACIOS: "500"` en AppWeb **y** en el Mock y borre el volumen (`docker compose down -v`).
Usuarios semilla (solo demo): `admin/admin123`, `portero/portero123`.

## Demo en 2 minutos
1. En Porteria escriba una placa y pulse **Registrar entrada y abrir brazo**: se consulta el sensor, el brazo abre y se registra el evento.
2. En el Panel haga clic en el puesto asignado (azul) para simular que el vehiculo llego: el sensor pasa a ocupado y el brazo se cierra solo.
3. Vuelva a Porteria y pulse **Registrar salida**: calcula tarifa, cobra en App1 y abre el brazo.
4. En el Panel pulse **Simular caida del Mock**: los puestos pasan a "sin lectura" y las entradas se bloquean. Restablezca y todo se recupera.
5. **Iniciar vehiculos automaticos** simula entradas y salidas aleatorias.

## Endpoints clave
- AppWeb: `GET/POST/PUT/DELETE /api/espacios`, `GET /api/registros`, `POST /api/registros/entrada`, `POST /api/registros/{id}/salida`, `GET /api/panel/resumen`, `GET /api/panel/plano`, `POST /api/brazo/{id}/abrir`, `GET /api/brazo/eventos`.
- Mock: `POST /mock/sensor/{puesto}/ocupar|liberar`, `GET /mock/sensor/{puesto}/estado`, `GET /mock/sensores`, `POST /mock/brazo/{puesto}/abrir|cerrar`, `POST /mock/auto/iniciar|detener`, `POST /mock/falla/activar|desactivar`.

## Pruebas
```bash
docker compose run --rm appweb pytest -q
```
Documentacion: `docs/arquitectura.md` (diagramas, flujos, resiliencia) y `docs/EQUIPO.md` (reparto para 9 estudiantes).
