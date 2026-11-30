package ec.edu.epn.invernaderos.servicio;

import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import static org.junit.jupiter.api.Assertions.*;

/** Cliente HTTP de la memoria visual contra un servicio falso (no necesita Docker). */
class MemoriaVisualTest {
    private HttpServer servidor;
    private MemoriaVisual memoria;
    private final AtomicReference<String> consulta = new AtomicReference<>();
    private final AtomicReference<byte[]> recibido = new AtomicReference<>();

    @BeforeEach void iniciar() throws IOException {
        servidor = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        servidor.createContext("/vector", intercambio -> {
            recibido.set(intercambio.getRequestBody().readAllBytes());
            responder(intercambio, 200, "{\"ok\": true, \"vector\": [0.5, -0.25, 1]}");
        });
        servidor.createContext("/registrar", intercambio -> {
            consulta.set(intercambio.getRequestURI().getRawQuery());
            intercambio.getRequestBody().readAllBytes();
            responder(intercambio, 400, "{\"ok\": false, \"error\": \"No existe el diagnóstico DIAG_X.\"}");
        });
        servidor.createContext("/foto", intercambio -> {
            if (intercambio.getRequestURI().getRawQuery().endsWith("falta.jpg")) {
                responder(intercambio, 404, "{\"ok\": false, \"error\": \"No existe la foto.\"}");
            } else {
                byte[] bytes = {1, 2, 3};
                intercambio.sendResponseHeaders(200, bytes.length);
                intercambio.getResponseBody().write(bytes);
                intercambio.close();
            }
        });
        servidor.start();
        memoria = new MemoriaVisual(URI.create("http://127.0.0.1:" + servidor.getAddress().getPort()));
    }

    @AfterEach void detener() { servidor.stop(0); }

    private static void responder(com.sun.net.httpserver.HttpExchange intercambio, int estado, String json)
            throws IOException {
        byte[] cuerpo = json.getBytes(StandardCharsets.UTF_8);
        intercambio.getResponseHeaders().add("Content-Type", "application/json");
        intercambio.sendResponseHeaders(estado, cuerpo.length);
        intercambio.getResponseBody().write(cuerpo);
        intercambio.close();
    }

    @Test void enviaLosBytesYLeeElVector(@TempDir Path dir) throws Exception {
        Path foto = dir.resolve("hoja.jpg");
        Files.write(foto, new byte[] {(byte) 0xFF, (byte) 0xD8, 7});
        assertArrayEquals(new double[] {0.5, -0.25, 1}, memoria.vector(foto));
        assertArrayEquals(Files.readAllBytes(foto), recibido.get());
    }

    @Test void muestraElErrorDelServicio(@TempDir Path dir) throws Exception {
        Path foto = dir.resolve("hoja.jpg");
        Files.write(foto, new byte[] {1});
        var error = assertThrows(IOException.class, () -> memoria.registrar(foto, 3, "DIAG_X", "Hoja baja ñ"));
        assertEquals("No existe el diagnóstico DIAG_X.", error.getMessage());
        assertEquals("cultivo=3&diagnostico=DIAG_X&etiqueta=Hoja%20baja%20%C3%B1", consulta.get());
    }

    @Test void pideLaImagenDeUnaReferencia() throws Exception {
        assertArrayEquals(new byte[] {1, 2, 3}, memoria.imagen("datos/referencias/sana-01.jpg"));
        assertNull(memoria.imagen("datos/referencias/falta.jpg"));
    }

    @Test void explicaComoLevantarElServicioSiNoResponde() {
        int puerto = servidor.getAddress().getPort();
        servidor.stop(0);
        var apagada = new MemoriaVisual(URI.create("http://127.0.0.1:" + puerto));
        var error = assertThrows(IOException.class, apagada::cargarReferencias);
        assertTrue(error.getMessage().contains("docker compose up -d --wait"), error.getMessage());
    }

    @Test void codificaSoloLosParametrosConValor() {
        var parametros = new LinkedHashMap<String, String>();
        parametros.put("ruta", "datos/fotos/a b.jpg");
        parametros.put("diagnostico", null);
        parametros.put("etiqueta", " ");
        assertEquals("ruta=datos%2Ffotos%2Fa%20b.jpg", MemoriaVisual.consulta(parametros));
        assertEquals("", MemoriaVisual.consulta(Map.of()));
    }

    @Test void encuentraLaCarpetaDeConsultas() {
        var consultas = MemoriaVisual.carpetaConsultas();
        assertNotNull(consultas);
        assertTrue(Files.isRegularFile(consultas.resolve("sana-01.jpg")));
    }
}
