# Migraciones de la base de datos

AppWeb aplica las migraciones de Alembic al iniciar y luego crea los datos de
demostración que falten. En una base vacía también se pueden crear las tablas
manualmente desde `appweb` con `alembic upgrade head`, usando `DATABASE_URL`.
Las tablas y columnas originales se conservan; se añade un índice a
`registros_parqueo.fecha_salida`.

## Base de datos creada con la versión anterior

La versión anterior creó las tablas sin registrar una versión en Alembic. Si
se conservó ese volumen, primero hay que comprobar que su estructura coincida
con la versión original del proyecto y guardar una copia de seguridad. Solo
entonces se puede registrar la migración inicial sin volver a crear tablas.
Desde la raíz del proyecto, con Docker Compose:

```bash
docker compose up -d db
docker compose build appweb
docker compose run --rm --no-deps appweb alembic stamp 0001_inicial
docker compose run --rm --no-deps appweb alembic upgrade head
docker compose up --build
```

No ejecutar `stamp` en una base vacía o con una estructura diferente: solo
registra una versión, no crea ni modifica las tablas. Si la base ya tiene una
versión de Alembic, basta ejecutar `alembic upgrade head`. No es necesario
borrar el volumen ni los datos existentes.

Para SQLite local, configure `DATABASE_URL` con la ruta de su base y ejecute
los dos comandos de Alembic desde `appweb` después de verificar la estructura.
Al trabajar en equipo, coordinar cualquier cambio futuro de columnas antes de
crear una migración nueva.
