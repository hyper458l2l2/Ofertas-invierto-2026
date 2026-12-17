import json
import time
import requests

from datetime import datetime, timezone
from pathlib import Path

# =====================================
# CONFIGURACIÓN DEL RADAR
# =====================================

PRESUPUESTO_TOTAL_MXN = 600

# Juego que sí o sí vas a comprar: se lee su precio actual en Steam.
NOMBRE_JUEGO = "Drunken Goddess Reflux"
APP_ID_JUEGO = 4150720

# Solo se usa si no se puede leer el precio del juego (por ejemplo, si Steam falla).
RESERVA_RESPALDO_MXN = 0.00

HORAS = 24
MAX_PAGINAS = 20
RESULTADOS_POR_PAGINA = 60

MONEDA = "MXN"
CAMBIO_RESPALDO = 20.0

SALIDA = Path("data/ofertas.json")

# =====================================
# SESIÓN
# =====================================

session = requests.Session()
session.headers.update({
    "User-Agent": "SteamDealsRadar/1.0"
})


# =====================================
# PRECIO DEL JUEGO PRIORITARIO
# =====================================

def precio_del_juego():
    """Precio actual en MXN (con oferta si la tiene) o None si no se pudo leer."""
    try:
        r = session.get(
            "https://store.steampowered.com/api/appdetails",
            params={
                "appids": APP_ID_JUEGO,
                "cc": "mx",
                "filters": "price_overview"
            },
            timeout=30
        )
        r.raise_for_status()

        datos = r.json()[str(APP_ID_JUEGO)].get("data")

        if not isinstance(datos, dict) or "price_overview" not in datos:
            return None

        return float(datos["price_overview"]["final"]) / 100

    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


# =====================================
# TIPO DE CAMBIO
# =====================================

def pesos_por_dolar():
    try:
        r = session.get(
            "https://open.er-api.com/v6/latest/USD",
            timeout=30
        )
        r.raise_for_status()

        cambio = float(r.json()["rates"][MONEDA])

        if cambio <= 0:
            raise ValueError("Tipo de cambio inválido")

        return cambio, "actualizado"

    except (requests.RequestException, ValueError, KeyError):
        return CAMBIO_RESPALDO, "respaldo"


# =====================================
# OBTENER OFERTAS
# =====================================

def obtener_ofertas():
    limite = int(time.time()) - HORAS * 3600

    ofertas = []
    vistos = set()

    for pagina in range(MAX_PAGINAS):

        r = session.get(
            "https://www.cheapshark.com/api/1.0/deals",
            params={
                "storeID": 1,
                "sortBy": "recent",
                "pageSize": RESULTADOS_POR_PAGINA,
                "pageNumber": pagina
            },
            timeout=30
        )

        r.raise_for_status()
        lote = r.json()

        if not isinstance(lote, list):
            raise ValueError("Respuesta inesperada de CheapShark")

        if not lote:
            break

        for o in lote:
            try:
                deal_id = o.get("dealID")
                ultima_actualizacion = int(o["lastChange"])

                if not deal_id or deal_id in vistos:
                    continue

                vistos.add(deal_id)

                if ultima_actualizacion >= limite:
                    ofertas.append(o)

            except (ValueError, TypeError, KeyError):
                continue

    return ofertas


# =====================================
# GENERAR INFORME JSON
# =====================================

def generar_archivo():

    # Reserva = precio actual del juego prioritario (600 - x = máximo).
    precio_juego = precio_del_juego()

    if precio_juego is None:
        reserva = RESERVA_RESPALDO_MXN
        estado_reserva = "respaldo"
    else:
        reserva = precio_juego
        estado_reserva = "actualizado"

    # Si el juego cuesta más que el presupuesto, no queda margen.
    reserva = min(max(reserva, 0), PRESUPUESTO_TOTAL_MXN)

    presupuesto_restante = PRESUPUESTO_TOTAL_MXN - reserva

    cambio, estado_cambio = pesos_por_dolar()

    if cambio <= 0:
        raise ValueError("Tipo de cambio no válido.")

    maximo_usd = presupuesto_restante / cambio

    ofertas = obtener_ofertas()
    resultados = []
    vistos_juegos = set()

    for o in ofertas:
        try:
            precio_usd = float(o["salePrice"])
            precio_normal_usd = float(o["normalPrice"])
            descuento = float(o["savings"])

            app_id = o.get("steamAppID")

            if precio_usd < 0 or precio_normal_usd < 0:
                continue

            # Solo ofertas que caben en el presupuesto restante.
            if precio_usd > maximo_usd:
                continue

            # Evitar repetir el mismo juego.
            identificador = app_id or o.get("dealID")

            if identificador in vistos_juegos:
                continue

            vistos_juegos.add(identificador)

            ultima_actualizacion = int(o["lastChange"])

            resultados.append({
                "id": o.get("dealID"),
                "titulo": o.get("title"),
                "steam_app_id": app_id,
                "precio_usd": round(precio_usd, 2),
                "precio_estimado_mxn": round(
                    precio_usd * cambio, 2
                ),
                "precio_normal_usd": round(
                    precio_normal_usd, 2
                ),
                "descuento_porcentaje": round(descuento, 2),
                "ultima_actualizacion_unix": ultima_actualizacion,
                "ultima_actualizacion_utc": datetime.fromtimestamp(
                    ultima_actualizacion,
                    timezone.utc
                ).isoformat(),
                "valoracion_oferta": o.get("dealRating"),
                "metacritic": o.get("metacriticScore"),
                "enlace": o.get("dealURL"),
                "imagen": o.get("thumb")
            })

        except (ValueError, TypeError, KeyError, OverflowError):
            continue

    resultados.sort(
        key=lambda x: x["ultima_actualizacion_unix"],
        reverse=True
    )

    documento = {
        "generado_utc": datetime.now(timezone.utc).isoformat(),
        "fuente": "CheapShark",
        "tienda": "Steam",
        "presupuesto_total_mxn": PRESUPUESTO_TOTAL_MXN,
        "juego_prioritario": NOMBRE_JUEGO,
        "reserva_compra_mxn": round(reserva, 2),
        "reserva_estado": estado_reserva,
        "presupuesto_restante_mxn": round(
            presupuesto_restante, 2
        ),
        "ventana_horas": HORAS,
        "paginas_maximas": MAX_PAGINAS,
        "resultados_por_pagina": RESULTADOS_POR_PAGINA,
        "resultados_consultados": len(ofertas),
        "resultados_validos": len(resultados),
        "tipo_cambio": {
            "moneda": MONEDA,
            "pesos_por_dolar": cambio,
            "estado": estado_cambio
        },
        "nota": (
            "Los precios MXN de las ofertas son conversiones estimadas desde USD. "
            "lastChange indica una actualización registrada por CheapShark, "
            "no necesariamente el inicio exacto del descuento."
        ),
        "ofertas": resultados
    }

    SALIDA.parent.mkdir(parents=True, exist_ok=True)

    SALIDA.write_text(
        json.dumps(
            documento,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    print("RADAR COMPLETADO")
    print(f"Presupuesto total: ${PRESUPUESTO_TOTAL_MXN:.2f} MXN")
    print(f"{NOMBRE_JUEGO}: ${reserva:.2f} MXN ({estado_reserva})")
    print(f"Disponible: ${presupuesto_restante:.2f} MXN")
    print(f"Ofertas encontradas: {len(resultados)}")
    print(f"Archivo: {SALIDA}")


if __name__ == "__main__":
    generar_archivo()
