# Monitoreo inteligente de cultivos e invernaderos

Proyecto de Fundamentos de Bases de Datos, Escuela Politécnica Nacional. El informe está en [docs/Informe_BD1.pdf](docs/Informe_BD1.pdf).

El sistema responde dos preguntas del agricultor:

1. **¿Qué está pasando en mi invernadero?** Los sensores (simulados) guardan mediciones. Cuando una medición incumple una regla del cultivo se abre una alerta con su recomendación.
2. **¿Qué tiene mi planta?** El agricultor sube una foto y el sistema devuelve las **5 fotos más parecidas** de una colección de **200 fotos de tomate con diagnóstico**. El diagnóstico y la solución de cada foto **solo se muestran cuando el agricultor la selecciona**.

## Quién hace qué

```text
                         ┌──────────── Docker ─────────────────────────┐
JavaFX (Invernaderos.exe) ── JDBC ──► PostgreSQL 17 + pgvector          │
   │  1. manda la foto por HTTP   │       ▲   3. Java busca las 5 más   │
   ▼                              │       │      cercanas (<=>)         │
servicio "memoria" (Python + CLIP) ── 2. vector de 512 ──┘              │
                         │  medidor horario (Java)                      │
                         └──────────────────────────────────────────────┘
```

| Parte | Responsabilidad |
| --- | --- |
| **Java + JavaFX** | Programa principal: interfaz, simulación de mediciones, alertas, buzón y búsqueda por similitud con pgvector (`FotoDao`). Se entrega como `Invernaderos.exe`. |
| **Python** (`python/memoria_visual.py`) | Servicio `memoria` en Docker: convierte fotos en vectores CLIP ViT-B/32, los guarda y sirve las fotos. Al arrancar carga solo las 200 referencias. JavaFX le habla por HTTP (`http://127.0.0.1:8000`). |
| **PostgreSQL + pgvector** | Las 9 tablas del MER, restricciones, disparadores de coherencia y la distancia coseno entre vectores. |

## Estructura

```text
database/   01_esquema.sql · 02_catalogos.sql · 03_datos_demo.sql · pruebas.sql · Dockerfile
java/       Proyecto Maven (interfaz, DAO, servicios, pruebas JUnit) · Dockerfile del medidor horario
python/     memoria_visual.py · requirements.txt · test_memoria_visual.py · Dockerfile del servicio de IA
datos/      referencias/ (200 fotos + referencias.csv) · consultas/ (8 fotos para probar) · fotos/ (fotos propias, local)
docs/       Informe, MER editable (.erd.json), diagrama y datos ilustrativos del diseño
empaquetar.ps1          Crea Invernaderos.exe con jpackage
.github/workflows/      Pruebas (SQL, JUnit, Python) y ejecutable de Windows en cada push
```

## Ejecutar en Windows

Solo necesitas **Docker Desktop** abierto. Desde la carpeta del repositorio, en PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --build --wait
```

Después abre **`Invernaderos.exe`**. No hace falta instalar Java ni Python: el paquete trae su propio Java.

- `docker compose up` crea la base con el esquema, los catálogos y los datos de demostración; arranca el **medidor**, que toma una lectura por sensor cada hora aunque la ventana esté cerrada, y el servicio **memoria**, que carga solo las **200 fotos de referencia**.
- La primera vez construye la imagen de IA (descarga PyTorch y CLIP, unos 1,5 GB en total) y tarda varios minutos. Las siguientes veces arranca en segundos.
- Para apagarlo: `docker compose down`. Los datos quedan guardados en el volumen de Docker.

### De dónde sale Invernaderos.exe

- **Desde GitHub:** cada push ejecuta el flujo *Pruebas y ejecutable*. En la pestaña **Actions**, abre la última ejecución y descarga el artefacto **Invernaderos-windows**. Descomprímelo y abre `Invernaderos.exe`.
- **En tu equipo** (necesitas JDK 17+ y Maven 3.9+ solo para generarlo): `.\empaquetar.ps1`. Queda en `dist\Invernaderos\Invernaderos.exe`.
- **Sin ejecutable, para desarrollar:** `mvn -f .\java\pom.xml javafx:run`.

## Recorrido de demostración

1. **Sensores.** Elige *Finca San José → Invernadero A2* y pulsa **Medir sensores**. Los valores siguen un ciclo diario realista (más calor al mediodía).
2. **Alerta.** Abre **Ingresar una lectura individual**, elige `SEN-TEMP-A2`, escribe `34.2` y guarda. Se crea una alerta por la regla *temperatura > 30 °C*. Si vuelves a registrar otra temperatura alta, no se repite la alerta mientras siga pendiente. Una lectura de más de 35 °C sí abre la alerta crítica.
3. **Buzón de alertas.** Selecciona la alerta, adjunta una foto de evidencia si quieres y pulsa **Marcar como resuelta**.
4. **Imágenes.** Pulsa **Elegir foto** (abre `datos/consultas` si la aplicación está dentro de la carpeta del proyecto), elige por ejemplo `tizon-tardio-01.jpg` y pulsa **Buscar parecidas**. Aparecen 5 fotos con su porcentaje de similitud, sin diagnóstico. Al pulsar una se muestran su **diagnóstico, descripción, qué hacer** y su fuente.
5. Para guardar una foto propia, elige el cultivo, el diagnóstico si ya lo confirmaste y pulsa **Guardar foto del cultivo**. Se copia en `datos/fotos/`.

## Modelo de datos

Nueve tablas y 17 claves foráneas ([esquema](database/01_esquema.sql), [MER editable](docs/MER_Invernaderos_Final.erd.json)):

- `catalogo` es jerárquico. Las magnitudes cuelgan del tipo de sensor que las mide (`CAT_TIPO_SENSOR → SEN_TEMP → MED_TEMP_AMB`), así la base impide registrar pH con un termómetro. Los diagnósticos (`CAT_DIAGNOSTICO`) guardan su descripción y su recomendación una sola vez, no repetidas en cada foto.
- `registro_fotografico` guarda la ruta, el origen, la fuente, la licencia, el hash SHA-256, el vector `vector(512)` y el diagnóstico (`id_diagnostico`, obligatorio para las fotos del dataset).
- Los disparadores verifican que:
  - cada valor de catálogo pertenezca a la categoría correcta;
  - la medición sea de una magnitud del sensor y esté en un rango físico posible (% entre 0 y 100, pH entre 0 y 14);
  - la alerta corresponda a una regla que realmente se incumple, para un cultivo vigente del mismo invernadero;
  - el estado *Resuelta* tenga fecha de resolución.
- La base trabaja en hora de Ecuador (`America/Guayaquil`) y tiene índices en las claves foráneas usadas en las uniones.


## Procedencia de las fotos

Las 200 referencias y las 8 fotos de consulta provienen de **PlantDoc** (Singh et al., 2020, *PlantDoc: A Dataset for Visual Plant Disease Detection*, CoDS-COMAD), publicado con licencia **CC BY 4.0**. Hay 25 fotos por diagnóstico: planta sana, tizón temprano, tizón tardío, Septoria, mancha bacteriana, moho de la hoja, virus del mosaico y virus del rizado amarillo. Se redujeron a 640 px como máximo. Se descartaron diagramas, collages y fotos que no eran de tomate o tenían la etiqueta equivocada. `referencias.csv` conserva la ruta original de cada foto en el dataset. PlantDoc reunió fotos publicadas en internet; algunas conservan la marca de agua de su sitio original.

La similitud es visual y sirve para orientar la revisión. El diagnóstico final debe confirmarlo una persona con formación agronómica.

