# Pruebas guardadas en GEOFLORA — 5 de noviembre de 2026

Base `geoflora`, compañía existente **GEOFLORA SAS (ID 1)**.
Abrir http://localhost:8084/odoo/action-1454 con su usuario habitual y GEOFLORA seleccionada.

| Caso | Documentos | Resultado |
|---|---|---|
| USD | QFAC0001–QFAC0003 → QFE0001 (ID 11959) | USD 600 = COP 1.925.868; TRM FE 3.209,78; tres cuotas USD 100, 200, 300 con vencimiento 30/11/2026. |
| COP | QFAC0004–QFAC0005 → QFE0002 (ID 11962) | COP 400.000; dos cuotas COP 150.000 y 250.000. |
| Pago parcial | QFAC0006 (ID 11953) | COP 100.000, pago 30.000, residual 70.000; reversión bloqueada. |
| Pendiente | QFAC0007 (ID 11955) | COP 80.000; disponible para demostrar reversión. |

Las cinco FACTURAS legalizadas y sus reversiones CQREV0001–CQREV0005 quedaron conciliadas con residual cero. El ingreso provisional se compensa con su reversión; ingreso y cartera del flujo quedan únicamente en las dos FE. Las cantidades facturadas netas de los pedidos se verificaron. Las reversiones USD conservan las TRM originales 3.100, 3.150 y 3.300.

Diarios de demostración: QFAC / PRUEBA PDF - FACTURAS provisionales; QREV / PRUEBA PDF - Reversión FACTURAS; QFE / PRUEBA PDF - FE acumulada. Cuentas de prueba: cartera 13059991 e ingreso 41359991. Clientes y producto identificados con PRUEBA PDF.

La reversión y la creación USD se ejecutaron mediante la interfaz y se capturaron sus pasos. La publicación contable de las dos FE se realizó en una prueba controlada que aisló generación y transmisión XML. **No se generó ni transmitió XML a DIAN**; el estado Registrado no acredita aceptación DIAN. No se cambió la configuración electrónica global de GEOFLORA.

Guía de 15 páginas con pantallazos reales:
`/home/jcerquera/desarrollo/geoflora_flujo_pdf_20261104/Geoflora_Flujo_Legalizacion_FACTURAS.pdf`
También adjunta a QFE0001.

La compañía auxiliar ID 5 de la demostración anterior quedó archivada y retirada de las compañías permitidas del administrador; sus registros se conservaron. El usuario temporal de capturas quedó archivado. Esta guía sustituye la demostración anterior: el flujo solicitado está en GEOFLORA SAS.

Los escenarios aplazados (plazos con varios vencimientos, recuperación especial de rechazo DIAN y pago dirigido a una cuota) siguen fuera de alcance.

## Ampliación: mismo diario sin FE

Versión 19.0.1.1.0 instalada el 5 de noviembre de 2026. El diario **INVOICE (USD)** de GEOFLORA SAS (ID 756) quedó configurado como **FACTURAS, reversión y acumulación (sin FE)**. Las acciones proponen ese diario cuando todos los originales lo comparten.

La acción ahora se llama **Generar factura acumulada**. En diario no electrónico ofrece **Publicar factura acumulada**, sin generar XML ni enviar a DIAN; sin marcar, crea un borrador. Conserva una cuota por origen y distingue la acumulación interna de la FE electrónica. Las facturas acumuladas no vuelven a ofrecerse como provisionales para reversar.

Se verificó este flujo en una transacción temporal, sin conservar facturas adicionales ni reversar documentos existentes. El PDF anterior documenta el flujo electrónico probado previamente; esta ampliación es una alternativa sin FE.
