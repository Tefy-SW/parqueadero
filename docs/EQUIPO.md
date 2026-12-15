# Reparto de trabajo para 9 estudiantes

Regla: cada persona es duena de una carpeta/archivos, asi se evitan conflictos de merge. La integracion se hace sobre los contratos (OpenAPI en `/api/docs` y `/mock/docs`).

| # | Rol | Entrega principal | Archivos que posee |
|---|-----|-------------------|--------------------|
| 1 | Lider tecnico / DevOps | docker-compose, nginx, CI (lint + pytest), revision de PRs, README | `docker-compose.yml`, `gateway/`, `.github/`, `README.md` |
| 2 | Datos | Modelos, esquemas, seed, migraciones (Alembic) | `appweb/app/models.py`, `schemas.py`, `database.py`, `seed.py` |
| 3 | API Espacios y Registros | CRUD, validaciones, paginacion, filtros | `appweb/app/routers/espacios.py`, `registros.py` |
| 4 | Tarifas y App1 de pagos | Reglas de tarifa, facturas, reintentos de cobro, pruebas | `services/tarifas.py`, `pagos_client.py`, `app1_pagos/`, `tests/` |
| 5 | Brazo y sincronizacion | Cliente del Mock, brazo, bucle de sync, resiliencia | `services/brazo.py`, `mock_client.py`, `sincronizacion.py`, `routers/brazo.py` |
| 6 | Mock (App 2) | Simulador de sensores, auto-simulacion, inyeccion de fallas, escenarios | `app2_mock/` |
| 7 | Seguridad y calidad | Login JWT + roles (Usuarios), logs estructurados, pruebas e2e | `routers/auth.py` (nuevo), `tests/e2e/` |
| 8 | Frontend Porteria | Formulario, camara/OCR, salida y cobro, UX | `frontend/index.html`, `js/porteria.js` |
| 9 | Frontend Dashboard | Plano por zonas, contadores, panel del simulador, accesibilidad | `frontend/dashboard.html`, `js/dashboard.js`, `css/` |

## Orden sugerido (3 sprints)
1. **Sprint 1 (contratos y base):** 1, 2 y 6 dejan listo el entorno, la BDD y el Mock. Todos leen `/api/docs`. 8 y 9 trabajan contra datos del Mock.
2. **Sprint 2 (funcionalidad):** 3, 4 y 5 completan APIs, tarifas y brazo. 8 y 9 integran. 7 inicia auth.
3. **Sprint 3 (calidad):** pruebas e2e (falla del Mock, pago caido, doble ingreso), logs, demo.

## Git
`main` (estable) <- `develop` <- `feature/<rol>-<tema>`. Todo cambio entra por Pull Request con al menos 1 revision. Commits pequenos y con mensaje claro.

## Mejoras pendientes sugeridas
- Login JWT y proteccion de rutas por rol (hoy hay usuarios semilla pero sin autenticacion).
- OCR de placas en la captura.
- Migraciones con Alembic en lugar de `create_all`.
- Si se escala `appweb`, ejecutar la sincronizacion en una sola replica (`RUN_SYNC=false` en las demas).
