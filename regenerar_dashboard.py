#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
regenerar_dashboard.py
----------------------
Descarga los Excel de VENTAS y COMPRAS desde Google Drive (server-side, sin CORS),
extrae las filas tal como las entrega XLSX.js en el navegador (salteando la
columna A vacia) e inyecta los datos como JSON dentro del dashboard HTML,
en la variable  const APP_DATA = ... ;

Soporta dos campanas: 2526 y 2627. El HTML incluye un selector.

Corre en GitHub Actions (ver .github/workflows/actualizar_dashboard.yml).
"""

import requests
import json
import openpyxl
import os
import datetime
from io import BytesIO

# ─── IDs de Google Drive ────────────────────────────────────────────
ARCHIVOS = {
    "2526": {
        "ventas":  "1qyGcHiDbI9S3eNaLbW6nsFPb211njPPP",
        "compras": "17OCs23CBQ4O6En7efejEgnrKkCd6-ckD",
    },
    "2627": {
        "ventas":  "1jXzje3Rg3reYCPfvZDk06kvBnPBO6WDq",
        "compras": "1B-JKT1VgnnYnEMarUzfKkjdkXTzzLOK1",
    },
}

CAMPANA_DEFAULT = "2526"

# Google Sheet del cotizador (para ingredientes activos / descripciones)
COTIZADOR_SHEET_ID = "1sBGkGzZuuBtkMuzo0h1t6IbE7EcSil1X"

# ─── Descarga desde OneDrive (con respaldo en Google Drive) ─────────
# Cada Excel tiene un vínculo "Cualquier persona con el vínculo puede ver" guardado
# como secreto de GitHub (variable de entorno). Si OneDrive falla, se usa Google Drive
# como antes y queda un aviso en GitHub Actions.
import base64 as _b64
import time as _time

_OD_HEADERS = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'}


def _onedrive_bytes(share_url):
    errores = []
    for intento in (1, 2):
        # Método A: vínculo + download=1
        try:
            sep = '&' if '?' in share_url else '?'
            r = requests.get(share_url + sep + 'download=1', headers=_OD_HEADERS, timeout=90, allow_redirects=True)
            if r.status_code == 200 and r.content[:2] == b'PK':
                return r.content, 'vinculo directo'
            errores.append(f'vinculo HTTP {r.status_code}')
        except Exception as e:
            errores.append(f'vinculo: {e}')
        # Método B: token anónimo de OneDrive personal
        try:
            enc = 'u!' + _b64.urlsafe_b64encode(share_url.encode()).decode().rstrip('=')
            tok = requests.post('https://api-badgerp.svc.ms/v1.0/token',
                                json={'appId': '5cbed6ac-a083-4e14-b191-b4ba07653de2'},
                                headers=_OD_HEADERS, timeout=30).json()['token']
            h = dict(_OD_HEADERS, Authorization='Badger ' + tok, Prefer='autoredeem')
            r = requests.get(f'https://my.microsoftpersonalcontent.com/_api/v2.0/shares/{enc}/driveitem/content',
                             headers=h, timeout=90, allow_redirects=True)
            if r.status_code == 200 and r.content[:2] == b'PK':
                return r.content, 'token anonimo'
            errores.append(f'token HTTP {r.status_code}')
        except Exception as e:
            errores.append(f'token: {e}')
        if intento == 1:
            _time.sleep(10)
    raise RuntimeError('; '.join(errores))


def descargar_excel(nombre, secreto, respaldo):
    """Devuelve el Excel como BytesIO: primero OneDrive; si no se puede, respaldo() (Google Drive)."""
    url = os.environ.get(secreto, '').strip()
    if url:
        try:
            data, metodo = _onedrive_bytes(url)
            print(f"  {nombre}: OneDrive ({metodo}), {len(data):,} bytes")
            return BytesIO(data)
        except Exception as e:
            print(f"::warning::{nombre}: no se pudo bajar de OneDrive ({e}). Se usa Google Drive: los datos pueden estar desactualizados.")
    else:
        print(f"::warning::{nombre}: falta el secreto {secreto}. Se usa Google Drive: los datos pueden estar desactualizados.")
    return respaldo()


# ─── Cifrado de los datos (la página pide la clave para verlos) ─────
# Los datos se publican cifrados con AES-256-GCM. La llave sale de la clave
# guardada en el secreto CLAVE_DATOS (PBKDF2-SHA256). La página (index.html)
# usa la misma sal e iteraciones para descifrar en el navegador.
# Si falta el secreto, el script se detiene SIN tocar index.html.
import hashlib as _hashlib
import unicodedata as _ud

_SAL_CLAVE = b'latitudsur-datos-v1'
_ITER_CLAVE = 310000


def cifrar_datos(app_data):
    clave = _ud.normalize('NFC', os.environ.get('CLAVE_DATOS', '')).strip()
    if not clave:
        raise RuntimeError("Falta el secreto CLAVE_DATOS: no se actualiza index.html (los datos no se publican sin cifrar).")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    llave = _hashlib.pbkdf2_hmac('sha256', clave.encode('utf-8'), _SAL_CLAVE, _ITER_CLAVE, 32)
    iv = os.urandom(12)
    plano = json.dumps(app_data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    ct = AESGCM(llave).encrypt(iv, plano, None)
    return {'v': 1, 'iv': _b64.b64encode(iv).decode(), 'ct': _b64.b64encode(ct).decode()}


# ─── Usuarios (version 2 del cifrado) ───────────────────────────────
# Cada usuario tiene su clave en un secreto (CLAVE_DIEGO, CLAVE_ALEXIS, ...).
# Los datos van en "paquetes" cifrados con llaves al azar; la clave de cada
# usuario solo abre la llave de SU paquete y su lista de pestañas.
#   - paquete "completo": todos los datos (Diego, Alexis)
#   - paquete "fletes": solo remitos/estancias de ENTREGAS y la llave de Fletes (Juan)
# Si no hay ningun secreto de usuario, se sigue con la clave unica (CLAVE_DATOS).
USUARIOS = {
    'diego':  {'nombre': 'Diego',  'paquete': 'completo', 'pestanas': 'todo',  'publico': True},
    'alexis': {'nombre': 'Alexis', 'paquete': 'completo', 'publico': True,
               'pestanas': ['cli', 'cob', 'pro', 'prov', 'stk', 'dem', 'fle', 'saldoAA', 'cot']},
    'juan':   {'nombre': 'Juan',   'paquete': 'fletes',   'publico': False, 'pestanas': ['fle', 'cot']},
}
_SAL_USUARIO = 'latitudsur-usuario-v2:'


def _clave_env(nombre):
    return _ud.normalize('NFC', os.environ.get(nombre, '')).strip()


def paquete_fletes(app_data):
    """Lo minimo para la pestaña Fletes: ENTREGAS (remito, cliente, estancia, producto, litros, fecha)."""
    return {
        'campanas': {c: {'entregas': (d or {}).get('entregas', [])} for c, d in (app_data.get('campanas') or {}).items()},
        'fletes_token': app_data.get('fletes_token', ''),
        'generado': app_data.get('generado', ''),
    }


def cifrar_usuarios(app_data):
    """Formato 2: {v:2, u:{huella_usuario:{iv,ct}}, p:{paquete:{iv,ct}}}. None si no hay usuarios configurados."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    claves = {u: _clave_env('CLAVE_' + u.upper()) for u in USUARIOS}
    activos = {u: c for u, c in claves.items() if c}
    if not activos:
        return None
    for u, c in activos.items():
        if len(c) < 8:
            raise RuntimeError(f"La clave de {u} es muy corta (minimo 8 caracteres): no se actualiza index.html.")
    if 'diego' not in activos:
        raise RuntimeError("Falta CLAVE_DIEGO: sin ella nadie con acceso completo podria entrar. No se actualiza index.html.")
    # Llave del Cotizador (para abrirlo dentro del dashboard sin otra clave)
    clave_cot = _clave_env('CLAVE_COTIZADOR')
    llave_cot = _hashlib.pbkdf2_hmac('sha256', clave_cot.encode('utf-8'), _SAL_CLAVE, _ITER_CLAVE, 32) if clave_cot else None

    def cifrar(llave, obj):
        iv = os.urandom(12)
        plano = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        return {'iv': _b64.b64encode(iv).decode(), 'ct': _b64.b64encode(AESGCM(llave).encrypt(iv, plano, None)).decode()}

    paquetes = {'completo': app_data, 'fletes': paquete_fletes(app_data)}
    llaves = {p: os.urandom(32) for p in paquetes}
    usados = {USUARIOS[u]['paquete'] for u in activos}
    out = {'v': 2, 'u': {}, 'p': {p: cifrar(llaves[p], paquetes[p]) for p in paquetes if p in usados}}
    for u, clave in activos.items():
        cfg = USUARIOS[u]
        sal = (_SAL_USUARIO + u).encode('utf-8')
        kek = _hashlib.pbkdf2_hmac('sha256', clave.encode('utf-8'), sal, _ITER_CLAVE, 32)
        acceso = {'n': cfg['nombre'], 'p': cfg['paquete'], 'k': _b64.b64encode(llaves[cfg['paquete']]).decode(),
                  't': cfg['pestanas'], 'pub': cfg['publico']}
        if llave_cot is not None:
            acceso['ck'] = _b64.b64encode(llave_cot).decode()
        huella = _hashlib.sha256((_SAL_USUARIO + u).encode('utf-8')).hexdigest()[:24]
        out['u'][huella] = cifrar(kek, acceso)
    print(f"  Usuarios: {', '.join(sorted(activos))} (cotizador integrado: {'si' if llave_cot else 'no'})")
    return out


def escribir_datos_cifrados(app_data):
    """Reemplaza APP_DATA_ENC en index.html por los datos cifrados."""
    v2 = cifrar_usuarios(app_data)
    enc = json.dumps(v2 if v2 is not None else cifrar_datos(app_data), separators=(',', ':'))
    with open('index.html', encoding='utf-8') as f:
        html = f.read()
    marker, cierre = 'const APP_DATA_ENC=', ';/*END_APP_DATA_ENC*/'
    s = html.find(marker)
    if s == -1:
        raise RuntimeError("No se encontro 'const APP_DATA_ENC=' en index.html")
    s += len(marker)
    e = html.find(cierre, s)
    if e == -1:
        raise RuntimeError("No se encontro el cierre ';/*END_APP_DATA_ENC*/' en index.html")
    html = html[:s] + enc + html[e:]
    # Control: que no quede ningun dato sin cifrar en la pagina
    if 'const APP_DATA=window.__LS_DATA__' not in html or html.count('const APP_DATA=') != 1:
        raise RuntimeError("index.html no tiene la estructura cifrada esperada: no se actualiza.")
    with open('index.html', 'w', encoding='utf-8') as f:
        f.write(html)
    print(f"\nindex.html actualizado (datos cifrados) — {len(html):,} caracteres")


def download_sheet_as_xlsx(sheet_id):
    """Descarga un Google Sheet publico como .xlsx."""
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=xlsx"
    r = requests.get(url, timeout=90)
    r.raise_for_status()
    content = r.content
    if content[:2] != b'PK':
        raise ValueError(f"El sheet {sheet_id} no descargo un Excel valido.")
    print(f"  Cotizador descargado: {len(content):,} bytes")
    return BytesIO(content)


def build_descripciones():
    """
    Devuelve un dict { PRODUCTO_UPPER: descripcion } desde la hoja COTIZADOR.
    Encabezados en fila 7: [2]=Producto [3]=Descripcion (0-based openpyxl).
    """
    try:
        f = descargar_excel("COTIZADOR 26-27", "ONEDRIVE_COTIZADOR_2627", lambda: download_sheet_as_xlsx(COTIZADOR_SHEET_ID))
        wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
        ws = wb['COTIZADOR'] if 'COTIZADOR' in wb.sheetnames else wb[wb.sheetnames[0]]
        desc = {}
        for row in ws.iter_rows(min_row=8, values_only=True):
            prod = row[2] if len(row) > 2 else None
            d = row[3] if len(row) > 3 else None
            if prod and str(prod).strip():
                desc[str(prod).strip().upper()] = (str(d).strip() if d else '')
        wb.close()
        print(f"  Descripciones cargadas: {len(desc)} productos")
        return desc
    except Exception as ex:
        print(f"  ERROR cargando descripciones: {ex}")
        return {}


def download_from_gdrive(file_id):
    """Descarga el archivo .xlsm original desde Google Drive."""
    session = requests.Session()
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    r = session.get(url, stream=True, timeout=90)
    r.raise_for_status()

    if 'text/html' in r.headers.get('Content-Type', ''):
        import re
        content = r.text
        token_match = re.search(r'confirm=([0-9A-Za-z_\-]+)', content)
        uuid_match = re.search(r'uuid=([0-9A-Za-z_\-]+)', content)
        if token_match:
            token = token_match.group(1)
            url2 = f"https://drive.google.com/uc?export=download&confirm={token}&id={file_id}"
            r = session.get(url2, stream=True, timeout=90)
        elif uuid_match:
            uuid = uuid_match.group(1)
            url2 = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t&uuid={uuid}"
            r = session.get(url2, stream=True, timeout=90)
        else:
            url2 = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
            r = session.get(url2, stream=True, timeout=90)
        r.raise_for_status()

    content = r.content
    if content[:2] != b'PK':
        raise ValueError(f"El archivo {file_id} no es un Excel valido. Primeros bytes: {content[:20]}")
    print(f"  Descargado: {len(content):,} bytes")
    return BytesIO(content)


def cell_to_js(v):
    """Convierte un valor de celda al tipo que XLSX.js entregaria (raw:true)."""
    if v is None:
        return None
    if isinstance(v, datetime.datetime):
        # XLSX.js con cellDates:true entrega un Date; en JSON usamos ISO
        # El dashboard usa toDate() que acepta strings ISO
        return v.strftime('%Y-%m-%dT%H:%M:%S')
    if isinstance(v, datetime.date):
        return v.strftime('%Y-%m-%dT%H:%M:%S')
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v
    return str(v)


def sheet_to_rows(ws, max_col=30):
    """
    Devuelve la hoja como lista de filas SIN la columna A vacia,
    replicando exactamente lo que XLSX.js entrega en el navegador
    (sheet_to_json con header:1). Cada fila es una lista de valores.
    """
    rows = []
    for row in ws.iter_rows(values_only=True):
        # Saltear la columna A (indice 0) para alinear con XLSX.js
        trimmed = row[1:max_col+1]
        rows.append([cell_to_js(v) for v in trimmed])
    # Quitar filas totalmente vacias al final
    while rows and all(v is None for v in rows[-1]):
        rows.pop()
    return rows


def leer_entregas(ws):
    """Hoja ENTREGAS: devuelve [[remito, cliente, estancia, producto, volumen, fecha], ...].
    - estancia (columna Observaciones): se muestra en el estado de cuenta.
    - producto/volumen/fecha: descuentan los retiros parciales de las ventas PENDIENTES."""
    hdr = None
    out = []
    for row in ws.iter_rows(values_only=True):
        t = [str(v).strip().upper() if v is not None else '' for v in row]
        if hdr is None:
            if 'RTO' in t and 'CLIENTE' in t:
                def col(*nombres):
                    return next((j for j, v in enumerate(t) if any(v.startswith(n) for n in nombres)), None)
                hdr = (t.index('RTO'), t.index('CLIENTE'), col('OBSERVACION', 'ESTANCIA'),
                       col('PRODUCTO'), col('VOLUMEN'), col('FECHA'))
            continue
        def val(j):
            return row[j] if j is not None and len(row) > j else None
        ir, ic, io, ip, iv, ifc = hdr
        rto, cli, est, prod, vol = val(ir), val(ic), val(io), val(ip), val(iv)
        if rto in (None, '') and (cli in (None, '') or prod in (None, '')):
            continue
        out.append([str(rto or '').strip(), str(cli or '').strip(), str(est or '').strip(),
                    str(prod or '').strip(), cell_to_js(vol), cell_to_js(val(ifc))])
    return out


def procesar_campana(camp, ids):
    print(f"\n=== Campana {camp} ===")
    print("Descargando VENTAS...")
    v_file = descargar_excel(f"VENTAS {camp}", f"ONEDRIVE_VENTAS_{camp}", lambda: download_from_gdrive(ids["ventas"]))
    print("Descargando COMPRAS...")
    c_file = descargar_excel(f"COMPRAS {camp}", f"ONEDRIVE_COMPRAS_{camp}", lambda: download_from_gdrive(ids["compras"]))

    print("Leyendo VENTAS (hojas VENTAS + STOCK)...")
    wb_v = openpyxl.load_workbook(v_file, read_only=True, data_only=True)
    ventas_rows = sheet_to_rows(wb_v['VENTAS'], max_col=30)
    entregas_rows = []
    try:
        if 'ENTREGAS' in wb_v.sheetnames:
            entregas_rows = leer_entregas(wb_v['ENTREGAS'])
        print(f"  ENTREGAS: {len(entregas_rows)} filas")
    except Exception as e:  # nunca frena la actualizacion por esto
        print(f"  ::warning::No se pudo leer la hoja ENTREGAS: {e}")
    stock_rows = sheet_to_rows(wb_v['STOCK'], max_col=25) if 'STOCK' in wb_v.sheetnames else []
    wb_v.close()

    print("Leyendo COMPRAS...")
    wb_c = openpyxl.load_workbook(c_file, read_only=True, data_only=True)
    compras_rows = sheet_to_rows(wb_c['COMPRAS'], max_col=30)
    wb_c.close()

    print(f"  VENTAS: {len(ventas_rows)} filas | STOCK: {len(stock_rows)} filas | COMPRAS: {len(compras_rows)} filas")
    return {
        "ventas": ventas_rows,
        "stock": stock_rows,
        "compras": compras_rows,
        "entregas": entregas_rows,
    }


def update_html(app_data):
    escribir_datos_cifrados(app_data)

def main():
    print("\nCargando descripciones (ingredientes activos) del cotizador...")
    descripciones = build_descripciones()

    app_data = {
        "generado": datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC'),
        "default": CAMPANA_DEFAULT,
        "descripciones": descripciones,
        "campanas": {},
        # Llave del Apps Script de descartes (pestaña Demanda). Viaja cifrada con el resto.
        # Si falta el secreto, la pestaña funciona igual y guarda los descartes en cada dispositivo.
        "demanda_token": os.environ.get("DEMANDA_TOKEN", "").strip(),
        "fletes_token": os.environ.get("FLETES_TOKEN", "").strip(),
    }
    for camp, ids in ARCHIVOS.items():
        try:
            app_data["campanas"][camp] = procesar_campana(camp, ids)
        except Exception as ex:
            print(f"  ERROR en campana {camp}: {ex}")
            app_data["campanas"][camp] = {"ventas": [], "stock": [], "compras": [], "error": str(ex)}

    update_html(app_data)
    total = {c: len(d.get("ventas", [])) for c, d in app_data["campanas"].items()}
    print(f"Listo. Filas de ventas por campana: {total}")


if __name__ == '__main__':
    main()
