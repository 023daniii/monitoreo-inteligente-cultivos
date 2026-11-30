package ec.edu.epn.invernaderos;

import javafx.application.Application;

/**
 * Punto de entrada del ejecutable (.exe). No extiende Application para que JavaFX arranque
 * aunque sus bibliotecas vayan en el classpath del paquete creado con jpackage.
 */
public final class Lanzador {
    private Lanzador() {}

    public static void main(String[] args) {
        Application.launch(Interfaz.class, args);
    }
}
