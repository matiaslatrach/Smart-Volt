import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from flask import Flask, jsonify, request


class SinRedirecciones(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Evita reenviar Authorization si el backend responde con una redirección.
        return None


def resumir(marcaciones):
    jornadas = {}
    for marca in marcaciones:
        tipo = marca["tipo"]
        if tipo not in {"ENTRADA", "SALIDA"}:
            raise ValueError("Tipo de marcación desconocido")
        jornada = jornadas.setdefault((marca["faenaId"], marca["jornada"]), {})
        jornada[tipo] = marca["fechaHora"]

    duraciones = [
        jornada["SALIDA"] - jornada["ENTRADA"]
        for jornada in jornadas.values()
        if "ENTRADA" in jornada and "SALIDA" in jornada
    ]
    return {
        "totalMarcaciones": len(marcaciones),
        "jornadasCompletas": len(duraciones),
        "jornadasAbiertas": sum(
            "ENTRADA" in jornada and "SALIDA" not in jornada
            for jornada in jornadas.values()
        ),
        "minutosRegistrados": sum(duraciones) // 60_000,
    }


def crear_app(backend_url=None):
    base = (backend_url or os.environ["SMARTVOLT_BACKEND_URL"]).rstrip("/")
    url = urlsplit(base)
    if (url.scheme not in {"http", "https"} or not url.hostname
            or url.username is not None or url.query or url.fragment
            or url.path):
        raise ValueError("SMARTVOLT_BACKEND_URL debe ser el origen HTTP(S) del backend")

    app = Flask(__name__)
    cliente = build_opener(SinRedirecciones())

    @app.get("/api/health")
    def salud():
        return jsonify(status="UP")

    @app.get("/api/reportes/asistencia")
    def reporte():
        autorizacion = request.headers.get("Authorization", "")
        if not autorizacion.lower().startswith("basic "):
            return jsonify(error="Se requiere una cuenta de operario"), 401

        consulta = Request(
            base + "/api/marcaciones",
            headers={"Authorization": autorizacion, "Accept": "application/json"},
        )
        try:
            with cliente.open(consulta, timeout=5) as respuesta:
                marcaciones = json.load(respuesta)
            if not isinstance(marcaciones, list):
                raise ValueError("El historial debe ser una lista")
            return jsonify(resumir(marcaciones)), 200, {"Cache-Control": "no-store"}
        except HTTPError as error:
            error.close()
            if error.code in {401, 403}:
                return jsonify(error="El backend rechazó la credencial o el rol"), error.code
        except (URLError, TimeoutError, OSError, ValueError, TypeError, KeyError):
            pass

        return jsonify(error="No se pudo consultar el historial de SmartVolt"), 502

    return app
