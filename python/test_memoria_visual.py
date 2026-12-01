"""Pruebas de la memoria visual.

    python -m unittest discover -s python -v
ServicioHttpTest no necesita la base. MemoriaVisualTest requiere la base de Docker sin fotos registradas.
Con PROBAR_CLIP=1 también se prueba el modelo real (descarga unos 338 MiB la primera vez).
"""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import memoria_visual as mv

CONSULTAS = mv.RAIZ / "datos" / "consultas"


def vector_falso(contenido):
    """Vector determinista de 512 valores derivado del hash de la foto."""
    return [byte / 255 for byte in sha256(contenido).digest()] * 16


class Servicio:
    """Levanta el servicio HTTP en un puerto libre durante una prueba."""
    def __enter__(self):
        self.servidor = mv.ThreadingHTTPServer(("127.0.0.1", 0), mv.Manejador)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.servidor.server_address[1]}"
        return self

    def __exit__(self, *errores):
        self.servidor.shutdown()
        self.servidor.server_close()

    def pedir(self, ruta, cuerpo=None, metodo=None):
        pedido = Request(self.base + ruta, data=cuerpo, method=metodo or ("POST" if cuerpo is not None else "GET"))
        try:
            with urlopen(pedido, timeout=10) as respuesta:
                return respuesta.status, respuesta.headers.get("Content-Type"), respuesta.read()
        except HTTPError as error:
            return error.code, error.headers.get("Content-Type"), error.read()


class ServicioHttpTest(unittest.TestCase):
    """Lo que JavaFX pide por HTTP: vector de una foto y la foto de una referencia."""
    def setUp(self):
        parche = patch.object(mv, "generar_embedding", side_effect=vector_falso)
        parche.start()
        self.addCleanup(parche.stop)

    def test_vector_de_una_foto(self):
        foto = (CONSULTAS / "septoria-01.jpg").read_bytes()
        with Servicio() as servicio:
            estado, _, cuerpo = servicio.pedir("/vector", foto)
            respuesta = json.loads(cuerpo)
            self.assertEqual(estado, 200)
            self.assertTrue(respuesta["ok"])
            self.assertEqual(respuesta["vector"], vector_falso(foto))

            estado, _, cuerpo = servicio.pedir("/vector", b"no es una foto")
            self.assertEqual(estado, 400)
            self.assertEqual(json.loads(cuerpo), {"ok": False, "error": "El archivo no es una imagen válida."})

            estado, _, cuerpo = servicio.pedir("/vector", b"")
            self.assertEqual(estado, 400)
            self.assertIn("No llegó ninguna foto", json.loads(cuerpo)["error"])

    def test_sirve_solo_fotos_dentro_de_datos(self):
        with Servicio() as servicio:
            estado, tipo, cuerpo = servicio.pedir("/foto?ruta=" + quote("datos/consultas/sana-01.jpg"))
            self.assertEqual((estado, tipo), (200, "image/jpeg"))
            self.assertEqual(cuerpo, (CONSULTAS / "sana-01.jpg").read_bytes())
            for ruta in ("datos/../python/memoria_visual.py", "../etc/passwd", "datos/referencias/referencias.csv"):
                self.assertEqual(servicio.pedir("/foto?ruta=" + quote(ruta))[0], 400, ruta)
            self.assertEqual(servicio.pedir("/foto?ruta=" + quote("datos/consultas/no-existe.jpg"))[0], 404)
            self.assertEqual(servicio.pedir("/otra")[0], 404)

    def test_registrar_exige_cultivo(self):
        foto = (CONSULTAS / "sana-01.jpg").read_bytes()
        with Servicio() as servicio:
            estado, _, cuerpo = servicio.pedir("/registrar", foto)
            self.assertEqual(estado, 400)
            self.assertEqual(json.loads(cuerpo)["error"], "Falta el cultivo de la foto.")


class MemoriaVisualTest(unittest.TestCase):
    def setUp(self):
        with mv.conectar() as conexion:
            total = conexion.execute("SELECT count(*) FROM registro_fotografico").fetchone()[0]
        self.assertEqual(total, 0, "Ejecuta las pruebas con una base sin fotos registradas.")
        self.clip_real = mv.generar_embedding
        parche = patch.object(mv, "generar_embedding", side_effect=vector_falso)
        self.modelo = parche.start()
        self.addCleanup(parche.stop)

    def tearDown(self):
        with mv.conectar() as conexion:
            conexion.execute("DELETE FROM registro_fotografico")

    def test_cargar_las_200_referencias_con_diagnostico(self):
        self.assertEqual(mv.cargar_referencias(), {"total": 200, "nuevas": 200})
        self.assertEqual(mv.cargar_referencias(), {"total": 200, "nuevas": 0})
        with mv.conectar() as conexion:
            filas = conexion.execute("""
                SELECT d.codigo, count(*), min(vector_dims(f.embedding)), bool_and(f.licencia = 'CC BY 4.0')
                FROM registro_fotografico f JOIN catalogo d ON d.id_catalogo = f.id_diagnostico
                GROUP BY d.codigo ORDER BY d.codigo""").fetchall()
        self.assertEqual(len(filas), 8)
        self.assertTrue(all(total == 25 and dims == 512 and licencia for _, total, dims, licencia in filas))

    def test_foto_propia_se_copia_y_no_se_duplica(self):
        with mv.conectar() as conexion:
            cultivo = conexion.execute("SELECT min(id_cultivo) FROM cultivo").fetchone()[0]
        foto = CONSULTAS / "sana-01.jpg"
        with TemporaryDirectory(dir=mv.RAIZ) as temporal, patch.object(mv, "FOTOS_PROPIAS", Path(temporal)):
            id_foto, nueva = mv.registrar(foto, origen="PROPIA", cultivo=cultivo, diagnostico="DIAG_SANA")
            self.assertTrue(nueva)
            copia = next(Path(temporal).iterdir())
            self.assertEqual(copia.read_bytes(), foto.read_bytes())
            copia.unlink()
            self.assertEqual(mv.registrar(foto, origen="PROPIA", cultivo=cultivo), (id_foto, False))
            self.assertTrue(copia.is_file())
        self.assertEqual(self.modelo.call_count, 1)

    def test_registro_fallido_no_deja_fila(self):
        foto = CONSULTAS / "mosaico-01.jpg"
        with TemporaryDirectory(dir=mv.RAIZ) as temporal, patch.object(mv, "FOTOS_PROPIAS", Path(temporal)):
            with patch.object(mv, "guardar_copia", side_effect=OSError("disco lleno")):
                with self.assertRaisesRegex(OSError, "disco lleno"):
                    mv.registrar(foto, origen="PROPIA", cultivo=1)
            with self.assertRaisesRegex(ValueError, "No existe el diagnóstico"):
                mv.registrar(foto, origen="PROPIA", cultivo=1, diagnostico="DIAG_INVENTADO")
            with self.assertRaises(ValueError):
                mv.registrar(Path(__file__), origen="PROPIA", cultivo=1)
        with mv.conectar() as conexion:
            self.assertEqual(conexion.execute("SELECT count(*) FROM registro_fotografico").fetchone()[0], 0)

    def test_servicio_registra_foto_propia_y_carga_referencias(self):
        with mv.conectar() as conexion:
            cultivo = conexion.execute("SELECT min(id_cultivo) FROM cultivo").fetchone()[0]
        foto = (CONSULTAS / "moho-hoja-01.jpg").read_bytes()
        with TemporaryDirectory(dir=mv.DATOS) as temporal, patch.object(mv, "FOTOS_PROPIAS", Path(temporal)), \
                Servicio() as servicio:
            ruta = f"/registrar?cultivo={cultivo}&diagnostico=DIAG_MOHO_HOJA&etiqueta={quote('Hoja baja')}"
            estado, _, cuerpo = servicio.pedir(ruta, foto)
            respuesta = json.loads(cuerpo)
            self.assertEqual((estado, respuesta["ok"], respuesta["nueva"]), (200, True, True), respuesta)
            self.assertEqual(json.loads(servicio.pedir(ruta, foto)[2])["nueva"], False)
            copia = next(Path(temporal).iterdir())
            self.assertEqual(copia.read_bytes(), foto)
            estado, _, cuerpo = servicio.pedir("/foto?ruta=" + quote(copia.relative_to(mv.RAIZ).as_posix()))
            self.assertEqual((estado, cuerpo), (200, foto))

            self.assertEqual(json.loads(servicio.pedir("/cargar", b"")[2]), {"ok": True, "total": 200, "nuevas": 200})
            self.assertEqual(json.loads(servicio.pedir("/salud")[2]), {"ok": True, "referencias": 200})

    @unittest.skipUnless(os.getenv("PROBAR_CLIP") == "1", "Activa PROBAR_CLIP=1 para usar el modelo real")
    def test_clip_real(self):
        vector = self.clip_real((CONSULTAS / "tizon-tardio-01.jpg").read_bytes())
        self.assertEqual(len(vector), 512)
        self.assertAlmostEqual(sum(v * v for v in vector), 1.0, places=4)


if __name__ == "__main__":
    unittest.main()
