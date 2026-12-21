# Dashboard Latitud Sur — memoria del proyecto

Dueño: Diego Benedettini (Latitud Sur S.A., Paraguay). Hablar en español rioplatense/paraguayo, con voseo, conciso.
Forma de trabajo que pide Diego: **analizar antes de actuar, confirmar antes de cambiar, nunca romper lo que funciona**.
Para cambios grandes, primero una maqueta.

Repos relacionados (los tres en GitHub de dgbenedettini, publicados con GitHub Pages):
- **Dashboard** (este): https://dgbenedettini.github.io/Dashboard/
- **Cotizador**: https://dgbenedettini.github.io/Cotizador/ (también se abre dentro del dashboard, pestaña Cotizador)
- **Fletes**: app Android del chofer + Apps Script de fletes. Ver su CLAUDE.md.

## Cómo funciona
- `index.html` es la página entera: los datos van **cifrados** dentro (`const APP_DATA_ENC=…;/*END_APP_DATA_ENC*/`)
  y el código de la app va en `<script type="text/plain" id="ls-app">`, que se ejecuta recién después de descifrar.
- `regenerar_dashboard.py` descarga los Excel de OneDrive (secretos `ONEDRIVE_*`; respaldo Google Drive `ARCHIVOS`),
  arma `app_data` y reescribe `index.html`. Lo corre `.github/workflows/actualizar_dashboard.yml`
  (disparado por el Apps Script "Disparador Latitud Sur" 7/12/18 h lun-sáb + cron de respaldo; `workflow_dispatch` siempre actualiza).
- Excel: `OPERATIVO/VENTAS/2627/VENTAS 2627.xlsm` (hojas VENTAS, STOCK, ENTREGAS, …), COMPRAS 26-27, y campaña 25-26.
  VENTAS (índices sin la columna A): 0 CAMPAÑA, 1 FECHA, 2 CLIENTE, 3 PRODUCTO, 8 VOLUMEN, 9 PRECIO, 11 TOTAL C/IVA,
  14 FACTURA N°, 16 STATUS, 17 PAGO U$S, 26 ESTADO (PENDIENTE/ENTREGADO), 27 RTO, 28 OBSERVACIONES. Encabezado en la fila 19.
  ENTREGAS: CAMPAÑA, FECHA, CLIENTE, PRODUCTO, VOLUMEN, RTO, Chofer, Observaciones (= estancia).

## Acceso (cifrado)
- AES-256-GCM, claves derivadas con PBKDF2-SHA256 (310 000 iteraciones).
- **Formato 2 (activo):** usuario + clave. Secretos `CLAVE_DIEGO`, `CLAVE_ALEXIS`, `CLAVE_JUAN`; roles en `USUARIOS`
  (`regenerar_dashboard.py`). Paquetes: `completo` (Diego, Alexis) y `fletes` (Juan: solo ENTREGAS + llave de Fletes).
  - Diego: todo. Alexis: Clientes, Cobranza, Productos, Pago Proveedores, Stock & PPP, Demanda, Fletes, Saldos AA, Cotizador.
  - Juan: Fletes y Cotizador (sin datos de ventas en su navegador).
  - Botón PÚBLICO/PRIVADO para Diego y Alexis. "Salir" borra lo recordado en el dispositivo.
  - Usuario nuevo: agregar en `USUARIOS` + secreto `CLAVE_<USUARIO>` + variable en el workflow.
- `CLAVE_COTIZADOR` (= `CLAVE_DATOS` del repo Cotizador): el dashboard guarda su llave para abrir el cotizador sin pedir clave.
- Si no hubiera ningún `CLAVE_<USUARIO>`, vuelve solo al formato 1 (clave única `CLAVE_DATOS`). La página entiende ambos.
- Nunca publicar datos sin cifrar. No imprimir datos de clientes en los logs públicos de Actions.

## Funciones agregadas (decisiones tomadas)
- **Cobranza:** desglose de facturas por cliente; vencimiento más próximo. Estado de cuenta PDF: en cada remito figura la
  **estancia** (de ENTREGAS/Observaciones; remitos agrupados "001-00001204/05/06" se separan).
- **Pendientes de entrega:** se descuentan los **retiros parciales** de ENTREGAS (mismo cliente+producto; primero remitos
  anotados en la venta, después fecha ≥ venta; se excluyen remitos de ventas ENTREGADAS por remito+cliente+producto).
  Si la venta ya salió entera de STOCK no se resta de nuevo. Misma lógica en el Cotizador.
- **Pago Proveedores:** todo monto en PAGO U$S cuenta como pagado (aunque STATUS diga DEBE).
- **Demanda:** previsión 45 días contra la campaña anterior, agrupado por ingrediente activo (sin concentración);
  descartes sincronizados con un Apps Script (`DEMANDA_TOKEN`).
- **Fletes:** pestaña con viajes, mapa (Leaflet + Esri), liquidación en Gs/km, tarifa sugerida por rango de litros
  (≤5.500 / 5.500–8.000 / >8.000), desvíos descontados, pagado, medir distancias, mapa grande, INICIO/FIN.
  Servidor: Apps Script de Fletes (`FLETES_TOKEN`; URL fija en el módulo). Botón "Traer datos del Excel ahora" dispara este workflow.
- **Cotizador:** pestaña con iframe a `/Cotizador/`.

## En pausa (Diego pidió dejarlo para después)
- Cargar ventas desde el dashboard hacia el Excel (escritura al Excel).
- **Facturación desde el dashboard** sobre talonario preimpreso A4 (no tienen factura electrónica). Ya hay maqueta
  (posiciones medidas sobre la hoja en blanco). Faltan definir: datos de clientes (¿FACTURACION HISTORICA / CONFIG del
  repo Cotizador?), IVA por producto, número (viene preimpreso), copias.

## Antes de publicar un cambio
1. Partir siempre del `main` actual de GitHub (el bot hace commits).
2. Probar: regresión de vistas (antes/después idénticas salvo lo pedido), sin errores JS, PC y celular.
3. Commit como Diego, `git push` directo a `main` (no crear ramas remotas: borrarlas da 403). Revisar que no haya una corrida en curso.
4. Lanzar el workflow y verificar que termine bien.
No renombrar `actualizar_dashboard.yml` ni la rama `main`. No quitar `ARCHIVOS` ni el respaldo de Google Drive. Mantener los reintentos del push.
