# Fuerza de Campo (`odone_field_force`)

App móvil offline para mercaderistas, impulsadores y supervisores, y su backend en Odoo 19.
La app es una PWA que sirve este mismo módulo en `/ff/app`: no hay proyecto móvil aparte ni
paso de compilación; se despliega con el módulo y se actualiza sola en los teléfonos.

## Puesta en marcha

1. Instalar el módulo. El administrador queda en el grupo **Fuerza de campo / Administrador**.
2. **Planeación › Puntos de venta**: marcar los contactos (direcciones del cliente o puntos
   propios) como punto de venta y darles ubicación (latitud, longitud y radio de geocerca).
   El ejecutivo que recibe las órdenes de surtido es el *Vendedor* del punto o el del cliente.
3. **Configuración › Usuarios de campo**: crear a cada persona con documento, rol y PIN
   (o desde Empleados con la acción «Crear usuarios de campo»). No consumen usuario de Odoo.
4. **Planeación › Ruteros**: responsable, fechas, puntos y días. Al confirmar se crean las visitas.
5. En el teléfono abrir `https://<dominio>/ff/app`, entrar con documento y PIN e instalarla
   («Agregar a pantalla de inicio»). Requiere HTTPS (cámara, GPS y trabajo sin conexión).

Parámetros (radio por defecto, precisión mínima del GPS, política de datos, responsable de
Mercadeo, etc.) en **Configuración › Ajustes**.

## Cómo funciona

- **Offline primero.** Todo lo que la persona registra se guarda en el teléfono (IndexedDB) y
  entra a una cola. Con red, la cola se envía en orden cronológico; las fotos van después.
- **Idempotencia.** Cada registro lleva un UUID generado en el teléfono. Odoo guarda lo recibido
  en `ff.sync.record` (**Configuración › Registro de sincronización**): un reenvío responde
  `duplicate` y un registro inválido responde `rejected` con su motivo, sin bloquear el resto.
- **Usuario público.** Los usuarios de campo se identifican con un token propio (`ff.token`);
  sus registros se crean con el usuario público y quedan sellados con el usuario de campo.
- **Odoo recalcula.** La distancia al punto y la geocerca se recalculan al recibir el check-in;
  lo que calcula la app es informativo.
- **Agotados.** Al cerrar la visita, los agotados generan una `ff.replenishment` y un pedido de
  venta en borrador (cliente = cliente del punto, entrega = punto, vendedor = ejecutivo) con una
  actividad para el ejecutivo. Confirmar o cancelar el pedido actualiza la orden de surtido.

## API (`/ff/api/v1`, JSON, `Authorization: Bearer <token>`)

| Método y ruta | Uso |
|---|---|
| `POST /auth/login` | Documento + PIN. Devuelve el token. 5 intentos fallidos bloquean 15 min. |
| `POST /auth/logout` | Revoca el token del dispositivo. |
| `GET /sync/pull` | Jornada completa del usuario (visitas, puntos, productos, checklists, motivos). Con `If-None-Match` responde 304 si nada cambió. |
| `POST /sync/push` | Lote de hasta 200 registros `{uuid, type, time, data}`. Respuesta por registro. |
| `POST /attachments` | Foto multipart ligada a la visita, idempotente por `uuid`. |

Tipos de registro: `consent`, `workday_start`, `workday_end`, `checkin`, `answers`,
`stockouts`, `checkout`, `not_done`. Los errores devuelven `{code, message, details}`.

La API no usa cookies: solo vale el token. Por eso admite peticiones desde otro origen
(`cors='*'`), que es como llama la app cuando va empaquetada para Android o iOS. En ese caso
la huella de la última descarga viaja como parámetro (`/sync/pull?etag=…`) y la respuesta sin
cambios es `{"unchanged": true}`.

## App empaquetada (Android / iOS)

La misma app de `static/app` se empaqueta con Capacitor desde un proyecto aparte
(`odone_field_force_mobile`), que copia estos archivos sin modificarlos. `js/config.js` detecta
si corre empaquetada: entonces el servidor de Odoo es configurable en la pantalla de ingreso,
no se registra el service worker y el botón Atrás del teléfono navega dentro de la app.

### Descarga de la app desde Odoo

En **Configuración › Versiones de la app** el administrador sube el archivo `.apk` (Android) o
`.ipa` (iPhone); la plataforma, la versión, el número de versión y el identificador se leen del
archivo. De cada plataforma se entrega la versión publicada con el número más alto.

La descarga **no es pública**. `/ff/app/android` y el archivo solo se entregan a quien se
identifica:

- **Usuario de Odoo** con sesión iniciada: ve la página completa (menú «Descargar app») y baja
  el archivo directo.
- **Usuario de campo** (sin usuario de Odoo): la página le pide documento y PIN, con el mismo
  bloqueo por intentos fallidos del ingreso. Al identificarse recibe un enlace firmado
  (`/ff/app/android/download?ticket=…`) que vence en 10 minutos y deja de servir si lo inactivan.
- **Desde la app**: después de ingresar, la versión web muestra el botón «App para Android» y
  la app instalada muestra el aviso de actualización cuando hay un número de versión mayor.
  Ambos piden el enlace con `POST /ff/api/v1/app/ticket`, que exige sesión.

Sin identificarse, la página no revela si hay una versión publicada ni cuál es.

**iPhone.** El `.ipa` es un archivo de pruebas **sin firmar** (lo compila el proyecto
`odone_field_force_mobile` en la nube). Un iPhone no instala una app bajada de una página: el
archivo se descarga en un computador desde la misma página (`/ff/app/ios/download`, con las
mismas reglas de acceso) y se firma al instalarlo por cable con un Apple ID, por ejemplo con
Sideloadly. Instalada así vence a los 7 días. Repartirla sin ese paso exige la cuenta del Apple
Developer Program (TestFlight o App Store). La app de iPhone no muestra aviso de actualización.

## Estructura

```
controllers/api.py     API REST          controllers/app.py   sirve la PWA y su service worker
models/ff_sync.py      push, pull y fotos
static/app/js/store.js estado, base local y cola de sincronización
static/app/js/main.js  pantallas (OWL)   static/app/js/components.js  GPS, cámara, barra
static/app/sw.js       caché de la app (los datos nunca se responden desde caché)
```

El service worker se sella con un hash del contenido de `static/app`: cualquier cambio en la
app hace que los teléfonos descarguen la versión nueva en la siguiente apertura.

## Pruebas

```
odoo-bin -d <bd> -u odone_field_force --test-tags /odone_field_force --stop-after-init
```

## Alcance actual y límites conocidos

Cubre el flujo de campo del MVP: acceso, jornada, ruta del día, check-in/out geolocalizados,
visita no realizada, checklists con fotos, agotados, orden de surtido y pedido sugerido,
autorización de datos, y revisión de visitas y cumplimiento en Odoo.

Pendiente o fuera de lo que una PWA puede hacer:

- **Seguimiento GPS en segundo plano y detección de GPS falso**: el navegador no lo permite.
  Se resuelve empaquetando esta misma app con Capacitor cuando se aborde esa fase.
- **Antifraude de hora**: se compara el reloj del teléfono contra el servidor al sincronizar
  (el navegador no expone la hora del satélite).
- Notificaciones push, acceso del ejecutivo a la app, mapa dentro de la app, lector de código
  de barras con la cámara, cifrado de la base local y visitas no programadas.
