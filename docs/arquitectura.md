# Arquitectura

```mermaid
flowchart LR
  subgraph Clientes
    P[App de Porteria / Captura]
    D[Panel de visualizacion]
  end
  P --> G[Gateway / Balanceador nginx]
  D --> G
  G --> W[AppWeb FastAPI]
  W --> DB[(BDD PostgreSQL)]
  W --> A1[App1 Pagos y facturacion]
  W -->|1. lee sensores cada 2 s| M[App2 Mockus: simulador de sensores]
  M -->|2. LIBRE / OCUPADO| W
  W -->|3. orden abrir/cerrar, solo con confirmacion| B[Brazo automatico simulado en el Mock]
  B -->|4. ABIERTO confirmado| W
  D -. simulacion manual de sensores .-> G
  G -. /mock/ .-> M
```

## Flujo de entrada
1. Porteria envia placa (y puesto opcional) a `POST /api/registros/entrada`.
2. AppWeb elige/valida el puesto y **consulta el sensor en el Mock**; si no esta LIBRE, o el Mock no responde, **no abre** y registra `ABRIR_DENEGADO`.
3. El Mock confirma `ABIERTO` -> se guarda el registro y el evento `ABRIR`.
4. Cuando el sensor pasa a OCUPADO (vehiculo estaciono) el bucle de sincronizacion cierra el brazo (`CERRAR`). Si nunca llega, cierra por timeout (30 s).

## Flujo de salida
`POST /api/registros/{id}/salida` -> calcula tarifa -> cobra en App1 -> guarda salida -> abre brazo (SALIDA) -> se cierra cuando el sensor pasa a LIBRE (o por timeout). Si el pago falla, el brazo NO se abre.

## Modelo de datos
```mermaid
erDiagram
  ESPACIOS ||--o{ REGISTROS_PARQUEO : "tiene"
  ESPACIOS ||--o{ EVENTOS_BRAZO : "genera"
  ESPACIOS { int id PK
    string zona
    string estado "LIBRE|OCUPADO|DESCONOCIDO"
    string mock_sensor_id UK
    bool brazo_abierto
    string brazo_motivo
    datetime brazo_abierto_desde }
  REGISTROS_PARQUEO { int id PK
    string placa
    datetime fecha_entrada
    datetime fecha_salida
    int espacio_id FK
    numeric costo
    string referencia_pago }
  EVENTOS_BRAZO { int id PK
    int espacio_id FK "null = evento del sistema"
    string accion
    string detalle
    datetime timestamp }
  USUARIOS { int id PK
    string username UK
    string password_hash
    string rol
    bool activo }
```

## Resiliencia
| Situacion | Comportamiento |
|---|---|
| Mock no responde (3 fallos seguidos) | `mock_online=false`, todos los puestos pasan a `DESCONOCIDO`, evento `MOCK_DESCONECTADO`, el dashboard muestra aviso |
| Entrada con Mock caido o sensor ocupado | Se niega (503/409), se hace rollback del registro y se guarda `ABRIR_DENEGADO` |
| Orden de abrir sin respuesta `ABIERTO` | No se da por abierto; evento `ABRIR_DENEGADO` |
| No se puede cerrar un brazo | Se reintenta en cada ciclo de sincronizacion |
| Mock vuelve | Los estados se reescriben desde los sensores, evento `MOCK_RECUPERADO` |
| App1 de pagos caida | La salida falla con 502 y el brazo permanece cerrado |
| Pago aprobado pero brazo no abre | Se responde `brazo_abierto=false` y se puede reintentar con `POST /api/brazo/{id}/abrir` |

Todo queda en la tabla `eventos_brazo` y en los logs de cada contenedor (`docker compose logs -f appweb`).
