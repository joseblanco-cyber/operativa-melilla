# utils/database.py
import re
import threading
import streamlit as st
import gspread
import pandas as pd
from datetime import datetime
from google.oauth2.service_account import Credentials

GOOGLE_SHEET_NAME = "Historico Operativas Mercadona Melilla"
GOOGLE_SHEET_TAB = "historico"
GOOGLE_SHEET_ACCESOS_TAB = "accesos_app"
GOOGLE_SHEET_USUARIOS_TAB = "usuarios_app"
APP_VERSION = "1.8.19"
GOOGLE_SHEET_ID_CHOFERES = "1sMTHjLMUVWsBLaOa6Bes9gpdache7DpagtFrNkz27vQ"
GOOGLE_SHEET_CHOFERES_TAB = "choferes_app"
COLUMNAS_CHOFERES = ["nombre", "activo", "telefono"]
_LOCK_CHOFERES = threading.RLock()

def conectar_google_sheets():
    scope = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    
    # Extraemos las credenciales guardadas en st.secrets
    info_creds = dict(st.secrets["gcp_service_account"])
    
    # Limpieza automática robusta: reemplazamos saltos de línea literales, 
    # quitamos espacios huérfanos y nos aseguramos de que el PEM sea puro.
    if "private_key" in info_creds:
        pk = info_creds["private_key"]
        # Si viene con '\n' textuales, los convertimos en saltos de línea reales
        pk = pk.replace("\\n", "\n")
        # Aseguramos que las líneas iniciales y finales queden limpias
        pk = pk.replace("-----BEGIN PRIVATE KEY-----", "-----BEGIN PRIVATE KEY-----\n")
        pk = pk.replace("-----END PRIVATE KEY-----", "\n-----END PRIVATE KEY-----")
        # Compactamos saltos de línea dobles accidentales
        pk = re.sub(r"\n+", "\n", pk)
        info_creds["private_key"] = pk.strip()

    creds = Credentials.from_service_account_info(
        info_creds,
        scopes=scope,
    )
    return gspread.authorize(creds)

def obtener_worksheet_historico():
    client = conectar_google_sheets()
    spreadsheet = client.open(GOOGLE_SHEET_NAME)
    try:
        return spreadsheet.worksheet(GOOGLE_SHEET_TAB)
    except gspread.WorksheetNotFound:
        return spreadsheet.add_worksheet(title=GOOGLE_SHEET_TAB, rows=1000, cols=30)

def asegurar_cabeceras_google_sheets(worksheet, columnas):
    """
    Optimizado para evitar exceso de cuota en Google Sheets.
    Solo lee la primera fila en vez de toda la hoja.
    """
    try:
        actuales = worksheet.row_values(1)
    except Exception:
        actuales = []

    if not actuales:
        worksheet.append_row(columnas, value_input_option="USER_ENTERED")
        return

    if actuales != columnas:
        faltantes = [c for c in columnas if c not in actuales]
        if faltantes:
            for i, col in enumerate(faltantes, start=len(actuales) + 1):
                worksheet.update_cell(1, i, col)

def guardar_historico_google_sheets_raw(df_hist, fecha_objetivo, modo):
    if df_hist.empty:
        raise ValueError("No hay servicios incluidos para guardar en Google Sheets.")

    df_hist = df_hist.copy()
    df_hist.insert(0, "fecha_registro", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    df_hist.insert(1, "id_generacion", f"{fecha_objetivo.strftime('%Y-%m-%d')}_{modo}")

    columnas = df_hist.columns.tolist()
    filas = df_hist.astype(str).values.tolist()

    worksheet = obtener_worksheet_historico()
    asegurar_cabeceras_google_sheets(worksheet, columnas)

    ultimo_error = None
    for intento in range(3):
        try:
            worksheet.append_rows(filas, value_input_option="USER_ENTERED")
            return len(filas)
        except Exception as e:
            ultimo_error = e
            texto_error = str(e)
            if "Quota exceeded" in texto_error or "Read requests" in texto_error or "Write requests" in texto_error:
                import time
                time.sleep(2 + intento * 3)
                continue
            raise

    raise ultimo_error

def cargar_historico_google_sheets():
    worksheet = obtener_worksheet_historico()
    registros = worksheet.get_all_records()
    if not registros:
        return pd.DataFrame()
    df = pd.DataFrame(registros)
    if "fecha_operativa" in df.columns:
        df["fecha_operativa"] = pd.to_datetime(df["fecha_operativa"], errors="coerce")
    return df

def obtener_worksheet_accesos():
    client = conectar_google_sheets()
    spreadsheet = client.open(GOOGLE_SHEET_NAME)
    try:
        worksheet = spreadsheet.worksheet(GOOGLE_SHEET_ACCESOS_TAB)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(title=GOOGLE_SHEET_ACCESOS_TAB, rows=1000, cols=20)

    columnas = ["fecha_hora", "session_id", "usuario", "nombre", "rol", "accion", "detalle", "app_version"]
    if not worksheet.get_all_values():
        worksheet.append_row(columnas, value_input_option="USER_ENTERED")
    return worksheet

def obtener_worksheet_usuarios():
    client = conectar_google_sheets()
    spreadsheet = client.open(GOOGLE_SHEET_NAME)
    try:
        worksheet = spreadsheet.worksheet(GOOGLE_SHEET_USUARIOS_TAB)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(title=GOOGLE_SHEET_USUARIOS_TAB, rows=1000, cols=20)

    columnas = [
        "usuario", "nombre", "rol", "activo", "salt",
        "password_hash", "forzar_cambio", "fecha_alta",
        "ultimo_cambio", "creado_por"
    ]
    valores = worksheet.get_all_values()
    if not valores:
        worksheet.append_row(columnas, value_input_option="USER_ENTERED")
        return worksheet

    primera_fila = [str(v).strip() for v in valores[0]]
    if primera_fila[:len(columnas)] != columnas:
        worksheet.insert_row(columnas, index=1, value_input_option="USER_ENTERED")
    return worksheet

def registros_usuarios_app():
    worksheet = obtener_worksheet_usuarios()
    valores = worksheet.get_all_values()
    if not valores:
        return []

    cabeceras = [str(v).strip() for v in valores[0]]
    registros = []
    for fila in valores[1:]:
        if not any(str(v).strip() for v in fila):
            continue
        registro = {}
        for i, cabecera in enumerate(cabeceras):
            if not cabecera:
                continue
            registro[cabecera] = fila[i] if i < len(fila) else ""
        registros.append(registro)
    return registros

def registrar_evento_app(accion, detalle=""):
    try:
        if "usuario_login" not in st.session_state:
            return
        worksheet = obtener_worksheet_accesos()
        fila = [
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            st.session_state.get("session_id", ""),
            st.session_state.get("usuario_login", ""),
            st.session_state.get("usuario_nombre", ""),
            st.session_state.get("usuario_rol", ""),
            accion,
            str(detalle),
            APP_VERSION,
        ]
        worksheet.append_row(fila, value_input_option="USER_ENTERED")
    except Exception:
        pass

def obtener_usuario_sheet(usuario, propagar_error=False):
    """
    Busca un usuario en la hoja usuarios_app.

    Por compatibilidad, el comportamiento normal sigue devolviendo (None, None)
    si Google Sheets falla. Durante el login puede usarse propagar_error=True
    para distinguir un problema de conexión de unas credenciales incorrectas.
    """
    usuario = str(usuario).strip()
    if not usuario:
        return None, None
    try:
        registros = registros_usuarios_app()
        for idx, r in enumerate(registros, start=2):
            if str(r.get("usuario", "")).strip() == usuario:
                return idx, r
    except Exception as e:
        if propagar_error:
            raise RuntimeError(
                f"No se pudo leer la hoja '{GOOGLE_SHEET_USUARIOS_TAB}': "
                f"{type(e).__name__}: {e}"
            ) from e
        return None, None
    return None, None

def actualizar_password_usuario_sheet(usuario, nueva_password, forzar_cambio=False):
    row_idx, datos = obtener_usuario_sheet(usuario)
    if not row_idx or not datos:
        raise ValueError("Usuario no encontrado.")

    worksheet = obtener_worksheet_usuarios()
    from utils.auth import hash_password
    salt, password_hash = hash_password(nueva_password)
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cabeceras = worksheet.row_values(1)
    mapa = {c: i + 1 for i, c in enumerate(cabeceras)}

    worksheet.update_cell(row_idx, mapa["salt"], salt)
    worksheet.update_cell(row_idx, mapa["password_hash"], password_hash)
    worksheet.update_cell(row_idx, mapa["forzar_cambio"], "SI" if forzar_cambio else "NO")
    worksheet.update_cell(row_idx, mapa["ultimo_cambio"], ahora)

def actualizar_estado_usuario_sheet(usuario, activo="NO"):
    row_idx, datos = obtener_usuario_sheet(usuario)
    if not row_idx or not datos:
        raise ValueError("Usuario no encontrado.")

    worksheet = obtener_worksheet_usuarios()
    cabeceras = worksheet.row_values(1)
    mapa = {c: i + 1 for i, c in enumerate(cabeceras)}

    if "activo" not in mapa:
        raise ValueError("La hoja usuarios_app no tiene columna activo.")

    worksheet.update_cell(row_idx, mapa["activo"], str(activo).strip().upper())

def eliminar_usuario_sheet(usuario):
    row_idx, datos = obtener_usuario_sheet(usuario)
    if not row_idx or not datos:
        raise ValueError("Usuario no encontrado.")

    worksheet = obtener_worksheet_usuarios()
    worksheet.delete_rows(row_idx)

# =========================================================
# TABLA MAESTRA DE CHOFERES: almacenamiento persistente
# =========================================================
def normalizar_tabla_choferes(df):
    """Valida la tabla completa sin rellenar datos desde DEFAULT_CHOFERES."""
    if df is None or any(c not in df.columns for c in COLUMNAS_CHOFERES):
        raise ValueError("La tabla debe incluir nombre, activo y telefono.")
    filas = []
    vistos = set()
    for i, fila in enumerate(df[COLUMNAS_CHOFERES].fillna("").itertuples(index=False, name=None), start=2):
        nombre, activo, telefono = (str(v).strip() for v in fila)
        nombre = " ".join(nombre.split())
        activo = activo.upper()
        if not nombre and not activo and not telefono:
            continue
        if not nombre:
            raise ValueError(f"Fila {i}: falta el nombre del chofer.")
        clave = nombre.casefold()
        if clave in ("otro", "sin asignar"):
            raise ValueError(f"Fila {i}: el nombre esta reservado por el generador.")
        if clave in vistos:
            raise ValueError(f"Fila {i}: nombre de chofer duplicado.")
        if activo not in ("SI", "NO"):
            raise ValueError(f"Fila {i}: activo debe ser SI o NO.")
        vistos.add(clave)
        filas.append([nombre, activo, telefono])
    if not filas:
        raise ValueError("La tabla de choferes no puede quedar vacia.")
    return pd.DataFrame(filas, columns=COLUMNAS_CHOFERES)


def _abrir_libro_choferes():
    # ID exacto: evita seleccionar un libro homonimo de Drive.
    return conectar_google_sheets().open_by_key(GOOGLE_SHEET_ID_CHOFERES)


def _leer_worksheet_choferes(worksheet):
    valores = worksheet.get("A:C", value_render_option="UNFORMATTED_VALUE")
    if not valores:
        return None, 0
    cabecera = [str(x).strip() for x in valores[0]]
    if cabecera != COLUMNAS_CHOFERES:
        raise ValueError("Cabeceras incorrectas en choferes_app. Se esperan nombre, activo, telefono.")
    filas = [list(fila[:3]) + [""] * max(0, 3 - len(fila)) for fila in valores[1:]]
    if not any(any(str(v).strip() for v in fila) for fila in filas):
        return None, len(valores)
    df = normalizar_tabla_choferes(pd.DataFrame(filas, columns=COLUMNAS_CHOFERES))
    return df, len(valores)


def cargar_choferes_google_sheets():
    """None solo si la tabla aun no existe o esta sin inicializar; los errores se propagan."""
    libro = _abrir_libro_choferes()
    try:
        hoja = libro.worksheet(GOOGLE_SHEET_CHOFERES_TAB)
    except gspread.WorksheetNotFound:
        return None
    df, _ = _leer_worksheet_choferes(hoja)
    return df


def guardar_choferes_google_sheets(df, esperado):
    """Solo master. Comprueba la version leida, escribe A:C en un lote y verifica leyendo de nuevo."""
    if st.session_state.get("usuario_rol") != "master":
        raise PermissionError("Solo el master puede guardar la tabla de choferes.")
    # Serializa los guardados concurrentes dentro del mismo proceso de Streamlit.
    with _LOCK_CHOFERES:
        nuevo = normalizar_tabla_choferes(df)
        libro = _abrir_libro_choferes()
        try:
            hoja = libro.worksheet(GOOGLE_SHEET_CHOFERES_TAB)
        except gspread.WorksheetNotFound:
            if esperado is not None:
                raise ValueError("La tabla cambio mientras la editabas. Actualiza la lista antes de guardar.")
            hoja = libro.add_worksheet(title=GOOGLE_SHEET_CHOFERES_TAB, rows=max(1000, len(nuevo) + 1), cols=3)
        actual, filas_usadas = _leer_worksheet_choferes(hoja)
        if (actual is None) != (esperado is None) or (actual is not None and not actual.equals(esperado)):
            raise ValueError("Otro usuario ha cambiado la tabla. Actualiza la lista y revisa tus cambios antes de guardar.")
        valores = [COLUMNAS_CHOFERES] + nuevo.values.tolist()
        fin = max(len(valores), filas_usadas)
        peticiones = []
        if fin > hoja.row_count:
            peticiones.append({"appendDimension": {"sheetId": hoja.id, "dimension": "ROWS", "length": fin - hoja.row_count}})
        # Una sola operacion atomica: las filas sobrantes se vacian en A:C.
        # stringValue conserva el telefono como texto y no interpreta formulas.
        peticiones.append({"updateCells": {
            "range": {"sheetId": hoja.id, "startRowIndex": 0, "endRowIndex": fin,
                      "startColumnIndex": 0, "endColumnIndex": 3},
            "rows": [{"values": [{"userEnteredValue": {"stringValue": v}} for v in fila]} for fila in valores],
            "fields": "userEnteredValue"
        }})
        libro.batch_update({"requests": peticiones})
        verificado, _ = _leer_worksheet_choferes(hoja)
        if verificado is None or not verificado.equals(nuevo):
            raise RuntimeError("Google Sheets no devolvio la tabla esperada tras el guardado.")
        return verificado
