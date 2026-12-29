import streamlit as st
import pandas as pd
import requests
import base64
import io

# ---------------------------------------------------
# FUNCIONES GITHUB
# ---------------------------------------------------

@st.cache_data(ttl=30, show_spinner=False)
def cargar_base_github(repo, path, token):

    try:

        url = f"https://api.github.com/repos/{repo}/contents/{path}"

        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3.raw"
        }

        res = requests.get(
            url,
            headers=headers
        )

        if res.status_code == 200:

            return pd.read_csv(
                io.StringIO(res.text)
            )

        return None

    except Exception:

        return None


def guardar_en_github(
    df,
    repo,
    path,
    token,
    commit_msg
):

    url = f"https://api.github.com/repos/{repo}/contents/{path}"

    headers = {

        "Authorization": f"token {token}",

        "Accept": "application/vnd.github.v3+json"

    }

    csv_bytes = df.to_csv(
        index=False
    ).encode("utf-8")

    content_b64 = base64.b64encode(
        csv_bytes
    ).decode("utf-8")

    res_get = requests.get(
        url,
        headers=headers
    )

    sha = (
        res_get.json().get("sha")
        if res_get.status_code == 200
        else None
    )

    payload = {

        "message": commit_msg,

        "content": content_b64

    }

    if sha:

        payload["sha"] = sha

    res_put = requests.put(
        url,
        headers=headers,
        json=payload
    )

    if res_put.status_code in [200, 201]:

        return (
            True,
            "Base histórica actualizada correctamente."
        )

    else:

        return (
            False,
            res_put.json().get(
                "message",
                "Error inesperado"
            )
        )

# ---------------------------------------------------
# CONFIGURACIÓN
# ---------------------------------------------------

st.set_page_config(
    page_title="Automatización de Cosecha",
    layout="wide"
)

st.title("🌽 Automatización de Cosecha")
st.markdown(
    """
    Construcción de la serie histórica de Automatización de Cosecha.
    """
)

# ---------------------------------------------------
# CONFIG GITHUB
# ---------------------------------------------------

gh_token = st.secrets["github"]["token"]

gh_repo = st.secrets["github"]["repo"]

gh_path_cosecha = (
    "datos_automatizacion_cosecha.csv"
)

# ---------------------------------------------------
# HISTÓRICO
# ---------------------------------------------------

df_historico = cargar_base_github(

    gh_repo,

    gh_path_cosecha,

    gh_token

)


# ---------------------------------------------------
# CORRECCIONES HISTÓRICAS (INDEPENDIENTES DE LA CARGA)
# ---------------------------------------------------
import json
import datetime
import re

COL_SERIE = "Número de serie"
COL_ORG_ID = "Ident de organización"
COL_ORG = "Nombre de organización"
RUTA_REGLAS = "correcciones_automatizacion_cosecha.json"
NOMBRES_MAQUINA = ["Nombre de máquina"]  # Confirmado con datos_automatizacion_cosecha.csv

def clave(valor):
    if pd.isna(valor):
        return ""
    v = str(valor).strip()
    if v.lower() in ("", "nan", "none", "<na>"):
        return ""
    return re.sub(r"\.0+$", "", v) if re.fullmatch(r"[0-9]+\.0+", v) else v

def nombre_columna_maquina(df):
    return next((c for c in NOMBRES_MAQUINA if c in df.columns), None)

def github_archivo(repo, path, token):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    r = requests.get(url, headers=headers, timeout=45)
    if r.status_code == 404:
        return None, None
    r.raise_for_status()
    info = r.json()
    if not isinstance(info, dict) or not info.get("sha") or info.get("type") != "file":
        raise RuntimeError(f"GitHub no devolvió metadatos válidos para {path}")
    if info.get("encoding") == "base64" and info.get("content"):
        contenido = base64.b64decode(info["content"])
    else:
        headers["Accept"] = "application/vnd.github.raw+json"
        raw = requests.get(url, headers=headers, timeout=90)
        raw.raise_for_status()
        contenido = raw.content
        if contenido.lstrip().startswith(b"{"):
            try:
                obj = json.loads(contenido)
                if isinstance(obj, dict) and ("content" in obj or "message" in obj):
                    raise RuntimeError(f"GitHub no entregó el archivo completo: {path}")
            except (ValueError, UnicodeDecodeError):
                pass
    if not contenido or not contenido.strip():
        raise RuntimeError(f"El archivo {path} se recibió vacío; operación cancelada")
    return contenido, info["sha"]

def github_escribir(repo, path, token, data, mensaje, sha=None):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    payload = {"message": mensaje, "content": base64.b64encode(data).decode("ascii")}
    if sha:
        payload["sha"] = sha
    r = requests.put(url, headers=headers, json=payload, timeout=90)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Error al guardar {path}: HTTP {r.status_code}: {r.text[:250]}")

@st.cache_data(ttl=30, show_spinner=False)
def cargar_reglas_cosecha(repo, token):
    data, _ = github_archivo(repo, RUTA_REGLAS, token)
    if data is None:
        return {"maquinas": {}}
    reglas = json.loads(data.decode("utf-8"))
    return {"maquinas": reglas.get("maquinas", {})}

def aplicar_reglas_cosecha(df, reglas):
    result = df.copy()
    if COL_SERIE not in result.columns:
        return result
    series = result[COL_SERIE].map(clave)
    col_maq = nombre_columna_maquina(result)
    for sn, cambio in reglas.get("maquinas", {}).items():
        mask = series.eq(sn)
        if col_maq and cambio.get("nombre_maquina"):
            result.loc[mask, col_maq] = cambio["nombre_maquina"]
        if COL_ORG_ID in result.columns and cambio.get("org_id"):
            result.loc[mask, COL_ORG_ID] = pd.to_numeric(cambio["org_id"], errors="coerce")
        if COL_ORG in result.columns and cambio.get("organizacion"):
            result.loc[mask, COL_ORG] = cambio["organizacion"]
        if "Sucursal" in result.columns and cambio.get("sucursal"):
            result.loc[mask, "Sucursal"] = cambio["sucursal"]
    return result

def corregir_historico_cosecha():
    st.subheader("🛠️ Unificar máquinas y organizaciones")
    st.caption("Las correcciones se aplican por número de serie a todo el histórico y a futuras cargas.")
    if df_historico is None or df_historico.empty or COL_SERIE not in df_historico.columns:
        st.warning("No hay base histórica con números de serie disponible.")
        return
    df = df_historico.copy()
    series = df[COL_SERIE].map(clave)
    opciones = sorted(x for x in series.unique() if x)
    if not opciones:
        st.warning("No hay números de serie válidos.")
        return
    sn = st.selectbox("Número de serie de la máquina", opciones)
    registros = df.loc[series.eq(sn)]
    st.metric("Registros históricos", len(registros))
    columnas = [c for c in [COL_SERIE, nombre_columna_maquina(df), COL_ORG_ID, COL_ORG, "Sucursal"] if c and c in df.columns]
    st.dataframe(registros[columnas].drop_duplicates(), use_container_width=True, hide_index=True)

    cambio = {}
    col_maq = nombre_columna_maquina(df)
    if col_maq:
        if st.checkbox("Unificar nombre de máquina"):
            nuevo = st.text_input("Nombre oficial de máquina").strip()
            if nuevo:
                cambio["nombre_maquina"] = nuevo
    else:
        st.warning("No encontré una columna de nombre de máquina. No se modifica ni se inventa una columna. Revisá cómo se llama en tu Excel.")

    if COL_ORG_ID in df.columns and COL_ORG in df.columns:
        if st.checkbox("Cambiar organización a la que pertenece esta máquina"):
            orgs = df[[COL_ORG_ID, COL_ORG] + (["Sucursal"] if "Sucursal" in df.columns else [])].copy()
            orgs["_id"] = orgs[COL_ORG_ID].map(clave)
            orgs = orgs.loc[orgs["_id"].ne("") & orgs[COL_ORG].notna() & orgs[COL_ORG].astype(str).str.strip().ne("")].drop_duplicates(subset=["_id"], keep="last")
            orgs = orgs.sort_values("_id")
            mapa = {r["_id"]: r for _, r in orgs.iterrows()}
            opciones_org = list(mapa.keys())
            if opciones_org:
                elegido = st.selectbox("Organización destino (Org ID)", opciones_org,
                    format_func=lambda x: f"{x} | {mapa[x][COL_ORG]}")
                fila = mapa[elegido]
                nombre_org = str(fila[COL_ORG]).strip()
                if not nombre_org or nombre_org.lower() == "nan":
                    st.warning("La organización destino no tiene un nombre válido.")
                else:
                    cambio["org_id"] = elegido
                    cambio["organizacion"] = nombre_org
                    if "Sucursal" in df.columns and pd.notna(fila.get("Sucursal")) and str(fila["Sucursal"]).strip():
                        cambio["sucursal"] = str(fila["Sucursal"]).strip()
                    st.caption("Se actualizan juntos Org ID, nombre de organización y sucursal disponible del destino.")
            else:
                st.warning("No hay organizaciones con Org ID para asignar.")
    else:
        st.warning("Falta Ident de organización o Nombre de organización; no se puede reasignar con seguridad.")

    if not cambio:
        st.info("Seleccioná una corrección para continuar.")
        return
    try:
        reglas = json.loads(json.dumps(cargar_reglas_cosecha(gh_repo, gh_token)))
    except Exception as e:
        st.error(f"No se pudieron leer las reglas: {e}")
        return
    reglas.setdefault("maquinas", {}).setdefault(sn, {}).update(cambio)
    corregido = aplicar_reglas_cosecha(df, reglas)
    campos = [c for c in [col_maq, COL_ORG_ID, COL_ORG, "Sucursal"] if c and c in df.columns]
    afectadas = (df[campos].fillna("").astype(str) != corregido[campos].fillna("").astype(str)).any(axis=1)
    st.metric("Filas que se modificarán", int(afectadas.sum()))
    if not afectadas.any():
        st.info("Los datos ya coinciden con los valores elegidos.")
        return
    antes = df.loc[afectadas, columnas].add_prefix("Antes: ")
    despues = corregido.loc[afectadas, campos].add_prefix("Después: ")
    st.dataframe(pd.concat([antes, despues], axis=1).head(100), use_container_width=True, hide_index=True)
    st.caption("Vista previa de las primeras 100 filas modificadas.")
    if st.checkbox("Confirmo que revisé los cambios"):
        if st.button("💾 Guardar corrección histórica", type="primary"):
            try:
                original, sha = github_archivo(gh_repo, gh_path_cosecha, gh_token)
                if original is None:
                    raise RuntimeError("El CSV histórico no existe en GitHub")
                if not pd.read_csv(io.BytesIO(original)).equals(df_historico):
                    raise RuntimeError("La base cambió desde que se cargó la página. Recargá y revisá la corrección.")
                reglas_actuales, sha_reglas = github_archivo(gh_repo, RUTA_REGLAS, gh_token)
                if reglas_actuales is not None and json.loads(reglas_actuales.decode("utf-8")) != cargar_reglas_cosecha(gh_repo, gh_token):
                    raise RuntimeError("Las reglas cambiaron. Recargá la aplicación.")
                respaldo = "respaldos/cosecha_" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S_%f") + ".csv"
                github_escribir(gh_repo, respaldo, gh_token, original, "Respaldo cosecha antes de corrección")
                github_escribir(gh_repo, RUTA_REGLAS, gh_token,
                    json.dumps(reglas, ensure_ascii=False, indent=2).encode("utf-8"), "Actualizar reglas cosecha", sha_reglas)
                github_escribir(gh_repo, gh_path_cosecha, gh_token, corregido.to_csv(index=False).encode("utf-8"),
                               "Corregir nombres y organización de cosecha", sha)
                st.cache_data.clear()
                st.success("✅ Cambios guardados. Respaldo: " + respaldo)
                st.rerun()
            except Exception as e:
                st.error(f"No se completó la operación: {e}. Revisá los commits antes de reintentar.")

tab_carga, tab_correcciones = st.tabs(["📥 Actualización semanal", "🛠️ Corrección histórica"])
with tab_carga:
    st.subheader(
        "📦 Estado de la Serie Histórica"
    )

    if (
        df_historico is not None
        and
        not df_historico.empty
    ):

        col1, col2, col3 = st.columns(3)

        with col1:

            st.metric(
                "📦 Registros Históricos",
                len(df_historico)
            )

        with col2:

            if "Número de serie" in df_historico.columns:

                st.metric(
                    "🚜 Máquinas Únicas",
                    df_historico["Número de serie"].nunique()
                )

        with col3:

            if "Semana Analizada" in df_historico.columns:
    
                ultima_semana = (
                    df_historico["Semana Analizada"]
                    .dropna()
                    .astype(str)
                    .iloc[-1]
                )
    
                st.metric(
                    "📅 Último Período",
                    ultima_semana
                )



    else:

        st.info(
            "Todavía no existe "
            "datos_automatizacion_cosecha.csv"
        )

    # ---------------------------------------------------
    # CARGA DE ARCHIVOS
    # ---------------------------------------------------

    st.subheader("📁 Carga de Archivos")

    uploaded_file = st.file_uploader(
        "1️⃣ Archivo de Automatización de Cosecha",
        type=["xlsx"]
    )

    uploaded_file_orgs = st.file_uploader(
        "2️⃣ Base Org ID y Sucursales",
        type=["csv"]
    )

    # ---------------------------------------------------
    # FECHAS DEL PERÍODO
    # ---------------------------------------------------

    st.subheader("📅 Período Analizado")

    col1, col2 = st.columns(2)

    with col1:
        fecha_inicio = st.date_input(
            "Fecha de inicio"
        )

    with col2:
        fecha_fin = st.date_input(
            "Fecha de terminación"
        )

    # ---------------------------------------------------
    # PROCESAMIENTO
    # ---------------------------------------------------

    if uploaded_file is not None:

        try:

            # --------------------------------------------
            # LECTURA DEL EXCEL
            # --------------------------------------------

            df = pd.read_excel(uploaded_file)

            st.success("✅ Archivo cargado correctamente")

            filas_originales = len(df)

            # --------------------------------------------
            # LIMPIEZA
            # --------------------------------------------

            df = df.dropna(how="all")

            if "Número de serie" in df.columns:

                df = df[
                    df["Número de serie"].notna()
                ]

            filas_limpias = len(df)

            # --------------------------------------------
            # CRUCE CON SUCURSALES
            # --------------------------------------------

            if uploaded_file_orgs is not None:

                try:

                    df_orgs = pd.read_csv(uploaded_file_orgs)

                    if (
                        "Ident de organización" in df.columns
                        and
                        "Org ID" in df_orgs.columns
                    ):

                        df_orgs_unique = (

                            df_orgs

                            .drop_duplicates(
                                subset=["Org ID"]
                            )

                            [["Org ID", "SUC?"]]

                            .rename(
                                columns={
                                    "SUC?": "Sucursal"
                                }
                            )

                        )

                        df["Ident de organización"] = pd.to_numeric(
                            df["Ident de organización"],
                            errors="coerce"
                        )

                        df_orgs_unique["Org ID"] = pd.to_numeric(
                            df_orgs_unique["Org ID"],
                            errors="coerce"
                        )

                        df = pd.merge(

                            df,

                            df_orgs_unique,

                            left_on="Ident de organización",

                            right_on="Org ID",

                            how="left"

                        )

                        if "Org ID" in df.columns:

                            df = df.drop(
                                columns=["Org ID"]
                            )

                        st.success(
                            "✅ Sucursales incorporadas correctamente"
                        )

                    else:

                        st.warning(
                            "⚠️ No se encontró la columna "
                            "'Identificador de organización'"
                        )

                except Exception as e:

                    st.warning(
                        f"⚠️ No se pudo realizar el cruce con sucursales: {e}"
                    )

            else:

                st.info(
                    "ℹ️ Sin base de sucursales cargada."
                )

            # --------------------------------------------
            # FECHAS DEL PERÍODO
            # --------------------------------------------

            df["Fecha de inicio"] = pd.to_datetime(
                fecha_inicio
            )

            df["Fecha de terminación"] = pd.to_datetime(
                fecha_fin
            )

            df["Fecha de carga"] = pd.Timestamp.now()

            df["Lote de Actualización"] = (
                pd.Timestamp.now()
                .strftime("%Y%m%d_%H%M")
            )

            df["Semana Analizada"] = (

                pd.to_datetime(fecha_inicio)
                .strftime("%Y-%m-%d")

                +

                " a "

                +

                pd.to_datetime(fecha_fin)
                .strftime("%Y-%m-%d")

            )

            # Nombres y asignaciones oficiales, también para futuras cargas.
            df = aplicar_reglas_cosecha(df, cargar_reglas_cosecha(gh_repo, gh_token))
            # ---------------------------------------------------
            # CONCATENAR HISTÓRICO
            # ---------------------------------------------------
        
            if (
        
                df_historico is not None
        
                and
        
                not df_historico.empty
        
            ):
        
                df_final = pd.concat(
                    [df_historico, df],
                    ignore_index=True
                )
        
                df_final = df_final.drop_duplicates()
        
            else:
        
                df_final = df.copy()


            # --------------------------------------------
            # MÉTRICAS
            # --------------------------------------------

            st.markdown("---")
            st.subheader("📊 Resumen del Lote")

            c1, c2, c3, c4 = st.columns(4)

            with c1:
                st.metric(
                    "Filas Originales",
                    filas_originales
                )

            with c2:
                st.metric(
                    "Filas Válidas",
                    filas_limpias
                )

            with c3:

                if "Número de serie" in df.columns:

                    st.metric(
                        "Máquinas Únicas",
                        df["Número de serie"].nunique()
                    )

            with c4:

                if "Nombre de organización" in df.columns:

                    st.metric(
                        "Organizaciones",
                        df["Nombre de organización"].nunique()
                    )

            # --------------------------------------------
            # VISTA PREVIA
            # --------------------------------------------

            st.markdown("---")
            st.subheader("👁️ Vista Previa")

            st.dataframe(
                df_final,
                use_container_width=True
            )

            st.markdown("---")

            st.subheader(
                "📌 Guardar Serie Histórica"
            )
        
            if st.button(
        
                "🚀 Actualizar Serie Histórica en GitHub",
        
                type="primary"
        
            ):
        
                with st.spinner(
                    "Guardando serie histórica..."
                ):
        
                    exito, mensaje = guardar_en_github(
        
                        df_final,
        
                        gh_repo,
        
                        gh_path_cosecha,
        
                        gh_token,
        
                        commit_msg=(
                            "Actualización "
                            "Automatización de Cosecha"
                        )
        
                    )
        
                    if exito:
        
                        st.success(mensaje)
        
                        st.cache_data.clear()
        
                    else:
        
                        st.error(mensaje)


            # --------------------------------------------
            # DESCARGA CSV
            # --------------------------------------------

            csv = (
                df_final
                .to_csv(index=False)
                .encode("utf-8")
            )


        except Exception as e:

            st.error(
                f"❌ Error al procesar archivo: {e}"
            )

    else:

        st.info(
            "Esperando carga del archivo de Automatización de Cosecha..."
        )

with tab_correcciones:
    corregir_historico_cosecha()
