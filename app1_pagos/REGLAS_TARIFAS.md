# Tarifas y pagos

Las tarifas nuevas se configuran al llamar `calcular_tarifa`; el equipo debe acordar sus importes antes de activarlas en AppWeb. Sin parámetros nuevos se conserva la tarifa vigente: USD 1 por hora, cinco minutos gratis y fracciones de 15 minutos.

`multiplicadores` asigna el factor de cada tipo de vehículo. `tarifa_nocturna` indica el precio por hora nocturna; por defecto el horario es 22:00 a 06:00, en la zona de las fechas recibidas (las fechas sin zona se interpretan como UTC). `tope_diario` limita cada bloque de 24 horas contado desde el ingreso. La gracia se evalúa sobre la estancia completa. Cada fracción iniciada se cobra completa según la hora de su inicio; el tope se aplica después del factor de vehículo y del precio nocturno. El total se redondea a centavos.

Ejemplo configurable: auto a USD 2/h de día y USD 1/h de noche, fracción de 60 minutos, ingreso a las 21:00 por tres horas: USD 4. Con factor de moto 0.5 y tope de USD 2 por bloque, el mismo recorrido cuesta USD 2.

App1 identifica cada operación por `registro_id`. Una repetición con la misma placa y monto devuelve la referencia original; datos distintos para el mismo registro producen HTTP 409. La factura se consulta con `GET /facturas/{referencia}`. Los datos son sólo en memoria y se pierden al reiniciar el servicio. AppWeb reintenta hasta tres veces los errores de red y HTTP 429/502/503/504, con pausas de 0.2 y 0.4 segundos; los errores de validación no se reintentan.

Pruebas: desde `appweb`, ejecutar `python -m pytest tests/test_tarifas.py`.
