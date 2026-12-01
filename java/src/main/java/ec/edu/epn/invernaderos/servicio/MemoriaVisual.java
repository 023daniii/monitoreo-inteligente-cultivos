package ec.edu.epn.invernaderos.servicio;

import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.URISyntaxException;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

/**
 * Cliente del servicio de memoria visual (python/memoria_visual.py) que corre en Docker.
 * La foto viaja como bytes por HTTP, así JavaFX no necesita Python instalado en el equipo.
 * La dirección se cambia con la variable MEMORIA_URL (por defecto http://127.0.0.1:8000).
 */
public final class MemoriaVisual implements AutoCloseable {
    private static final Duration CONEXION = Duration.ofSeconds(5);
    private static final Duration CORTO = Duration.ofMinutes(2);
    private static final Duration CARGA = Duration.ofMinutes(30);

    private final URI base;
    private final HttpClient cliente;

    public MemoriaVisual() {
        this(URI.create(urlPorDefecto()));
    }

    public MemoriaVisual(URI base) {
        this.base = URI.create(base.toString().replaceAll("/+$", "") + "/");
        this.cliente = HttpClient.newBuilder().connectTimeout(CONEXION).build();
    }

    static String urlPorDefecto() {
        String url = System.getenv("MEMORIA_URL");
        return url == null || url.isBlank() ? "http://127.0.0.1:8000" : url.strip();
    }

    /** Vector CLIP de 512 valores de la foto indicada. */
    public double[] vector(Path foto) throws IOException {
        var valores = pedir(post("vector", Map.of(), Files.readAllBytes(foto), CORTO)).getAsJsonArray("vector");
        double[] vector = new double[valores.size()];
        for (int i = 0; i < vector.length; i++) vector[i] = valores.get(i).getAsDouble();
        return vector;
    }

    /** Guarda una foto propia del cultivo. Devuelve {"id", "nueva"}. */
    public JsonObject registrar(Path foto, int cultivo, String diagnostico, String etiqueta) throws IOException {
        var parametros = new LinkedHashMap<String, String>();
        parametros.put("cultivo", Integer.toString(cultivo));
        parametros.put("diagnostico", diagnostico);
        parametros.put("etiqueta", etiqueta);
        return pedir(post("registrar", parametros, Files.readAllBytes(foto), CORTO));
    }

    /** Registra las 200 fotos de datos/referencias que falten. Devuelve {"total", "nuevas"}. */
    public JsonObject cargarReferencias() throws IOException {
        return pedir(post("cargar", Map.of(), new byte[0], CARGA));
    }

    /** Bytes de una foto registrada (ruta guardada en la base, p. ej. datos/referencias/x.jpg); null si no existe. */
    public byte[] imagen(String ruta) throws IOException {
        var pedido = HttpRequest.newBuilder(direccion("foto", Map.of("ruta", ruta))).timeout(CORTO).GET().build();
        var respuesta = enviar(pedido, HttpResponse.BodyHandlers.ofByteArray());
        if (respuesta.statusCode() == 404) return null;
        if (respuesta.statusCode() != 200) {
            throw new IOException(error(new String(respuesta.body(), StandardCharsets.UTF_8), respuesta.statusCode()));
        }
        return respuesta.body();
    }

    private HttpRequest post(String ruta, Map<String, String> parametros, byte[] cuerpo, Duration espera) {
        return HttpRequest.newBuilder(direccion(ruta, parametros))
            .timeout(espera)
            .header("Content-Type", "application/octet-stream")
            .POST(HttpRequest.BodyPublishers.ofByteArray(cuerpo))
            .build();
    }

    URI direccion(String ruta, Map<String, String> parametros) {
        String consulta = consulta(parametros);
        return base.resolve(ruta + (consulta.isEmpty() ? "" : "?" + consulta));
    }

    /** Parámetros de la URL codificados; se omiten los vacíos. */
    static String consulta(Map<String, String> parametros) {
        return parametros.entrySet().stream()
            .filter(e -> e.getValue() != null && !e.getValue().isBlank())
            .map(e -> codificar(e.getKey()) + "=" + codificar(e.getValue()))
            .collect(Collectors.joining("&"));
    }

    private static String codificar(String texto) {
        return URLEncoder.encode(texto, StandardCharsets.UTF_8).replace("+", "%20");
    }

    private JsonObject pedir(HttpRequest pedido) throws IOException {
        var respuesta = enviar(pedido, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        JsonObject json;
        try {
            json = JsonParser.parseString(respuesta.body()).getAsJsonObject();
        } catch (JsonParseException | IllegalStateException error) {
            throw new IOException("Respuesta inesperada de la memoria visual (HTTP " + respuesta.statusCode() + ").");
        }
        if (respuesta.statusCode() != 200 || !json.has("ok") || !json.get("ok").getAsBoolean()) {
            throw new IOException(error(respuesta.body(), respuesta.statusCode()));
        }
        return json;
    }

    private <T> HttpResponse<T> enviar(HttpRequest pedido, HttpResponse.BodyHandler<T> manejador) throws IOException {
        try {
            return cliente.send(pedido, manejador);
        } catch (ConnectException error) {
            throw new IOException(sinConexion(), error);
        } catch (HttpTimeoutException error) {
            throw new IOException("La memoria visual tardó demasiado en responder.", error);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            throw new IOException("Se canceló la petición a la memoria visual.", error);
        }
    }

    String sinConexion() {
        return "No se pudo conectar con la memoria visual en " + base
            + ". Desde la carpeta del proyecto ejecuta: docker compose up -d --wait";
    }

    /** Mensaje de error que devuelve el servicio en {"ok": false, "error": "..."}. */
    static String error(String cuerpo, int estado) {
        try {
            var json = JsonParser.parseString(cuerpo).getAsJsonObject();
            if (json.has("error")) return json.get("error").getAsString();
        } catch (RuntimeException ignorada) {
            // No era JSON: se informa el código HTTP.
        }
        return "La memoria visual respondió con el código HTTP " + estado + ".";
    }

    @Override public void close() {
        // HttpClient no necesita cierre explícito en Java 17.
    }

    /** Carpeta datos/consultas del proyecto, para abrir ahí el selector de fotos; null si no se encuentra. */
    public static Path carpetaConsultas() {
        var lugares = new ArrayList<Path>(List.of(Path.of("").toAbsolutePath().normalize()));
        try {
            lugares.add(Path.of(MemoriaVisual.class.getProtectionDomain().getCodeSource().getLocation().toURI()));
        } catch (URISyntaxException | SecurityException | NullPointerException ignorada) {
            // Basta con el directorio de trabajo.
        }
        for (var lugar : lugares) {
            for (var candidato = lugar; candidato != null; candidato = candidato.getParent()) {
                var consultas = candidato.resolve("datos/consultas");
                if (Files.isDirectory(consultas)) return consultas;
            }
        }
        return null;
    }
}
