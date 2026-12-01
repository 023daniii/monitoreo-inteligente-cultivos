"""Memoria visual: convierte fotos en vectores CLIP de 512 números y los guarda en PostgreSQL.

Python solo genera y guarda embeddings. La búsqueda de las 5 fotos más parecidas la hace Java
con pgvector. En Docker corre como servicio HTTP (comando ``http``) y JavaFX le habla por la red,
así no hace falta instalar Python en el equipo. Comandos:

    python python/memoria_visual.py http [--puerto 8000]    # servicio que usa JavaFX (el de Docker)
    python python/memoria_visual.py cargar-referencias      # registra las 200 fotos del dataset
    python python/memoria_visual.py vector FOTO.jpg         # imprime el vector en JSON
    python python/memoria_visual.py registrar FOTO.jpg --cultivo 1 [--diagnostico DIAG_SANA]
"""
import argparse
import csv
import json
import mimetypes
import os
import sys
import threading
import time
from functools import lru_cache
from hashlib import sha256
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlparse

import psycopg
from PIL import Image, ImageOps

MODELO = "CLIP ViT-B/32"
RAIZ = Path(__file__).resolve().parent.parent
REFERENCIAS = RAIZ / "datos" / "referencias"
FOTOS_PROPIAS = RAIZ / "datos" / "fotos"
DATOS = RAIZ / "datos"
FORMATOS = {"JPEG": ".jpg", "PNG": ".png"}
MAXIMO_FOTO = 10_000_000  # bytes


def conectar():
    return psycopg.connect(
        host=os.getenv("DB_HOST") or "127.0.0.1",
        port=os.getenv("DB_PORT") or "5432",
        dbname=os.getenv("POSTGRES_DB") or "monitoreo_inteligente_cultivos",
        user=os.getenv("POSTGRES_USER") or "invernadero",
        password=os.getenv("POSTGRES_PASSWORD") or "invernadero_local",
        options="-c timezone=America/Guayaquil",
        connect_timeout=5,
    )


@lru_cache(maxsize=1)
def cargar_modelo():
    import clip

    return clip.load("ViT-B/32", device="cpu", download_root=os.getenv("CLIP_CACHE"))


def extension(contenido):
    """Comprueba que los bytes sean una foto JPEG o PNG y devuelve su extensión."""
    try:
        with Image.open(BytesIO(contenido)) as foto:
            formato = foto.format
            foto.verify()
    except Exception as error:
        raise ValueError("El archivo no es una imagen válida.") from error
    if formato not in FORMATOS:
        raise ValueError("Usa una foto JPEG o PNG.")
    return FORMATOS[formato]


def generar_embedding(contenido):
    import torch

    with Image.open(BytesIO(contenido)) as imagen:
        rgb = ImageOps.exif_transpose(imagen).convert("RGB")
    modelo, preprocesar = cargar_modelo()
    with torch.inference_mode():
        vector = modelo.encode_image(preprocesar(rgb).unsqueeze(0)).float()
        vector = torch.nn.functional.normalize(vector, dim=-1)
    return vector[0].tolist()


def vector_de_contenido(contenido):
    extension(contenido)
    return generar_embedding(contenido)


def vector_de(ruta):
    return vector_de_contenido(Path(ruta).read_bytes())


def literal_vector(valores):
    return "[" + ",".join(str(valor) for valor in valores) + "]"


def ruta_relativa(ruta):
    try:
        return Path(ruta).resolve().relative_to(RAIZ).as_posix()
    except ValueError as error:
        raise ValueError(f"{ruta} debe estar dentro de la carpeta del proyecto.") from error


def guardar_copia(destino, contenido):
    destino.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destino.parent) as temporal:
        archivo = Path(temporal) / destino.name
        archivo.write_bytes(contenido)
        archivo.replace(destino)


def registrar(ruta=None, *, origen, contenido=None, cultivo=None, diagnostico=None, fuente=None, licencia=None,
              etiqueta=None):
    """Guarda la foto con su vector. Devuelve (id_foto, True si es nueva). Una foto repetida se reconoce por SHA-256.

    La foto llega como ruta o, desde el servicio HTTP, como bytes en ``contenido``. Las fotos propias
    se copian a datos/fotos; las del dataset se registran con su ruta dentro del proyecto."""
    if origen == "PROPIA" and cultivo is None:
        raise ValueError("Una foto propia debe asociarse a un cultivo.")
    if origen == "DATASET" and (cultivo is not None or not (fuente and licencia and diagnostico)):
        raise ValueError("Una referencia del dataset necesita fuente, licencia y diagnóstico, sin cultivo.")
    if origen not in ("PROPIA", "DATASET"):
        raise ValueError("Origen inválido.")

    if contenido is None:
        contenido = Path(ruta).read_bytes()
    huella = sha256(contenido).hexdigest()
    ext = extension(contenido)
    destino = FOTOS_PROPIAS / (huella + ext) if origen == "PROPIA" else None
    ruta_bd = ruta_relativa(destino if destino else ruta)

    with conectar() as conexion:
        existente = conexion.execute(
            "SELECT id_foto, ruta_imagen FROM registro_fotografico WHERE hash_imagen = %s", (huella,)
        ).fetchone()
        if existente:
            # Si se borró la copia local de una foto propia, se vuelve a guardar.
            archivo = RAIZ / existente[1]
            if destino and archivo == destino and not archivo.is_file():
                guardar_copia(destino, contenido)
            return existente[0], False

        id_diagnostico = None
        if diagnostico:
            fila = conexion.execute(
                """SELECT d.id_catalogo FROM catalogo d JOIN catalogo c ON c.id_catalogo = d.id_padre
                   WHERE d.codigo = %s AND c.codigo = 'CAT_DIAGNOSTICO'""", (diagnostico,)
            ).fetchone()
            if fila is None:
                raise ValueError(f"No existe el diagnóstico {diagnostico}.")
            id_diagnostico = fila[0]

        vector = literal_vector(generar_embedding(contenido))
        nueva = conexion.execute(
            """
            INSERT INTO registro_fotografico (ruta_imagen, origen, id_cultivo, id_diagnostico, fuente,
                                              licencia, etiqueta, embedding, modelo_embedding, hash_imagen)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s)
            ON CONFLICT ON CONSTRAINT registro_fotografico_uq4 DO NOTHING
            RETURNING id_foto
            """,
            (ruta_bd, origen, cultivo, id_diagnostico, fuente, licencia, etiqueta, vector, MODELO, huella),
        ).fetchone()
        if nueva is None:
            return conexion.execute(
                "SELECT id_foto FROM registro_fotografico WHERE hash_imagen = %s", (huella,)
            ).fetchone()[0], False
        # Si falla la copia, la excepción revierte el INSERT.
        if destino:
            guardar_copia(destino, contenido)
        return nueva[0], True


def cargar_referencias(avisar=lambda mensaje: None):
    """Registra las fotos de datos/referencias/referencias.csv que aún no están en la base."""
    with open(REFERENCIAS / "referencias.csv", encoding="utf-8", newline="") as archivo:
        filas = list(csv.DictReader(archivo))
    nuevas = 0
    for numero, fila in enumerate(filas, start=1):
        _, nueva = registrar(REFERENCIAS / fila["archivo"], origen="DATASET", diagnostico=fila["diagnostico"],
                             fuente=fila["fuente"], licencia=fila["licencia"], etiqueta=fila["etiqueta"])
        nuevas += nueva
        if numero % 20 == 0 or numero == len(filas):
            avisar(f"Referencias procesadas: {numero} de {len(filas)}")
    return {"total": len(filas), "nuevas": nuevas}


def contar_referencias():
    with conectar() as conexion:
        return conexion.execute("SELECT count(*) FROM registro_fotografico WHERE origen = 'DATASET'").fetchone()[0]


def ruta_de_foto(ruta):
    """Archivo de una foto registrada. Solo se sirven fotos JPG o PNG dentro de datos/."""
    archivo = (RAIZ / (ruta or "")).resolve()
    if not archivo.is_relative_to(DATOS.resolve()) or archivo.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        raise ValueError("Ruta de foto no permitida.")
    if not archivo.is_file():
        raise FileNotFoundError("No existe la foto.")
    return archivo


class Manejador(BaseHTTPRequestHandler):
    """Servicio que usa JavaFX. Las fotos viajan como bytes en el cuerpo y las respuestas son JSON.

    GET  /salud                       -> {"ok", "referencias"}
    GET  /foto?ruta=datos/...         -> bytes de la foto
    POST /vector                      -> {"ok", "vector"}
    POST /registrar?cultivo=&diagnostico=&etiqueta=  -> {"ok", "id", "nueva"}
    POST /cargar                      -> {"ok", "total", "nuevas"}
    """
    candado = threading.Lock()  # CLIP y los registros se atienden de uno en uno.
    server_version = "MemoriaVisual/1.0"

    def do_GET(self):
        url = urlparse(self.path)
        parametros = parse_qs(url.query)
        if url.path == "/salud":
            self.atender(lambda: {"referencias": contar_referencias()})
        elif url.path == "/foto":
            try:
                archivo = ruta_de_foto(parametros.get("ruta", [""])[0])
                contenido = archivo.read_bytes()
            except ValueError as error:
                self.responder_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(error)})
                return
            except OSError:
                self.responder_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "No existe la foto."})
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mimetypes.guess_type(archivo.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(contenido)))
            self.end_headers()
            self.wfile.write(contenido)
        else:
            self.responder_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Ruta desconocida: {url.path}"})

    def do_POST(self):
        url = urlparse(self.path)
        parametros = {clave: valores[0] for clave, valores in parse_qs(url.query).items()}
        if url.path == "/vector":
            self.atender(lambda: {"vector": vector_de_contenido(self.leer_foto())}, bloquear=True)
        elif url.path == "/registrar":
            def registrar_propia():
                if not parametros.get("cultivo", "").isdigit():
                    raise ValueError("Falta el cultivo de la foto.")
                id_foto, nueva = registrar(origen="PROPIA", contenido=self.leer_foto(),
                                           cultivo=int(parametros["cultivo"]),
                                           diagnostico=parametros.get("diagnostico") or None,
                                           etiqueta=parametros.get("etiqueta") or None)
                return {"id": id_foto, "nueva": nueva}
            self.atender(registrar_propia, bloquear=True)
        elif url.path == "/cargar":
            self.atender(lambda: cargar_referencias(registrar_mensaje), bloquear=True)
        else:
            self.responder_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Ruta desconocida: {url.path}"})

    def leer_foto(self):
        largo = int(self.headers.get("Content-Length") or 0)
        if largo <= 0:
            raise ValueError("No llegó ninguna foto.")
        if largo > MAXIMO_FOTO:
            raise ValueError("La foto supera los 10 MB.")
        return self.rfile.read(largo)

    def atender(self, operacion, bloquear=False):
        try:
            if bloquear:
                with self.candado:
                    respuesta = operacion()
            else:
                respuesta = operacion()
            self.responder_json(HTTPStatus.OK, {"ok": True, **respuesta})
        except ValueError as error:
            self.responder_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(error)})
        except Exception as error:  # El error se devuelve a JavaFX en lugar de cerrar el servicio.
            registrar_mensaje(f"Error en {self.path}: {error!r}")
            self.responder_json(HTTPStatus.INTERNAL_SERVER_ERROR,
                                {"ok": False, "error": str(error) or type(error).__name__})

    def responder_json(self, estado, datos):
        cuerpo = json.dumps(datos).encode("utf-8")
        self.send_response(estado)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, formato, *args):
        if not self.path.startswith("/salud"):
            registrar_mensaje(f"{self.address_string()} {formato % args}")


def registrar_mensaje(mensaje):
    print(mensaje, file=sys.stderr, flush=True)


def cargar_al_iniciar(intentos=30, espera=2):
    """Carga las referencias que falten antes de abrir el servicio. Reintenta mientras la base arranca."""
    for intento in range(1, intentos + 1):
        try:
            resultado = cargar_referencias(registrar_mensaje)
            registrar_mensaje(f"Memoria visual: {resultado['nuevas']} referencias nuevas de {resultado['total']}.")
            return True
        except psycopg.OperationalError as error:
            registrar_mensaje(f"La base aún no responde ({intento}/{intentos}): {error}")
            time.sleep(espera)
        except Exception as error:  # El servicio arranca igual; la carga se puede repetir desde JavaFX.
            registrar_mensaje(f"Error al cargar las referencias: {error!r}")
            break
    registrar_mensaje("No se pudieron cargar las referencias; se pueden cargar desde la pestaña Imágenes.")
    return False


def servir(puerto, cargar=True):
    if cargar:
        cargar_modelo()
        cargar_al_iniciar()
    servidor = ThreadingHTTPServer(("0.0.0.0", puerto), Manejador)
    registrar_mensaje(f"Memoria visual escuchando en el puerto {puerto}.")
    try:
        servidor.serve_forever()
    finally:
        servidor.server_close()


def main():
    parser = argparse.ArgumentParser(description="Memoria visual de cultivos (CLIP + pgvector).")
    comandos = parser.add_subparsers(dest="comando", required=True)
    comandos.add_parser("cargar-referencias", help="Registra las 200 fotos de referencia.")
    http = comandos.add_parser("http", help="Servicio HTTP que usa JavaFX (el que corre en Docker).")
    http.add_argument("--puerto", type=int, default=int(os.getenv("MEMORIA_PUERTO") or 8000))
    http.add_argument("--sin-cargar", action="store_true", help="No cargar las referencias al iniciar.")
    vector = comandos.add_parser("vector", help="Imprime el vector de una foto.")
    vector.add_argument("ruta", type=Path)
    alta = comandos.add_parser("registrar", help="Registra una foto propia de un cultivo.")
    alta.add_argument("ruta", type=Path)
    alta.add_argument("--cultivo", type=int, required=True)
    alta.add_argument("--diagnostico")
    alta.add_argument("--etiqueta")
    args = parser.parse_args()
    try:
        if args.comando == "http":
            servir(args.puerto, cargar=not args.sin_cargar)
        elif args.comando == "cargar-referencias":
            resultado = cargar_referencias(print)
            print(f"Memoria visual: {resultado['nuevas']} referencias nuevas de {resultado['total']}.")
        elif args.comando == "vector":
            print(json.dumps(vector_de(args.ruta)))
        else:
            id_foto, nueva = registrar(args.ruta, origen="PROPIA", cultivo=args.cultivo,
                                       diagnostico=args.diagnostico, etiqueta=args.etiqueta)
            print(f"Foto {id_foto}: {'registrada' if nueva else 'ya estaba registrada (SHA-256)'}.")
    except (OSError, ValueError, psycopg.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
