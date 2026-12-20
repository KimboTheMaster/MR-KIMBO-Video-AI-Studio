# MR. KIMBO Video AI Studio v0.7.3 — Precision Edition

## Alcance de la primera etapa

**Comparación visual de dos modelos IA en un mismo fotograma.**
Basado en la v0.7.2 Quality Edition + Fade; no modifica aquella rama,
ni su prerelease, ni los videos existentes.

### Uso

1. En **Quitar fondo**, elige tu **Modelo A** normal (por defecto ISNet Anime).
2. En **Precision Edition / Comparar IA**, elige **Modelo B**
   (por defecto BiRefNet General Lite).
3. **Instala el modelo B en Modelos IA si aún no está disponible.**
   La comparación no descarga modelos por sorpresa.
4. Selecciona el segundo de vista previa, el rango IN/OUT y los filtros.
5. Pulsa **Comparar modelos IA A / B**, y revisa en el panel derecho
   **Tablero, Blanco, Negro, Máscaras alfa y Diferencias**.
6. Pulsa **Usar modelo A** o **Usar modelo B** para decidir qué modelo
   empleará la próxima exportación completa.

No se muestra puntuación de «mejor IA». Se muestra el porcentaje de píxeles
cuya diferencia de alfa supera 25/255; **no** representa calidad objetiva.

### Seguridad y rendimiento

- Se extrae **un solo fotograma RGB** y se entrega idéntico a A y B.
- Los modelos se ejecutan **secuencialmente** para reducir presión de VRAM,
  con los mismos parámetros de resolución, borde, dehalo, suavidad,
  antiparpadeo, spill y transición alfa.
- No se cambia el modelo seleccionado hasta pulsar expresamente A o B.
- Se guardan copias separadas de **ALFA_MODELO_A.png** y
  **ALFA_MODELO_B.png**, además de las cinco vistas en una carpeta
  `<video>_COMPARACION_MODELOS` al lado del archivo original.
  Una comparación repetida recibe un nombre distinto, sin sobrescribir.
- La cancelación se revisa antes de extraer, antes de cada modelo y antes
  de escribir resultados. Si el usuario detiene durante una inferencia ONNX,
  ésta puede completar su llamada antes de cancelar.
- Esta etapa **no** edita máscaras del video completo ni mezcla dos modelos
  automáticamente: eso requiere un sistema de correspondencia temporal
  y una interfaz de retoque no destructiva que serán una etapa posterior.
- No se activa ningún envío externo de videos ni de fotogramas.
- La selección original del modelo y toda la exportación VP9+Opus
  y Fade In/Out de la v0.7.2 continúan disponibles.

### Validación

Las pruebas sintetizan máscaras de dos modelos, comparan que ambos
reciben los mismos píxeles y ajustes, validan cinco vistas, detección de
modelos ausentes/idénticos, cancelación antes del procesado, conservación
del origen, repetición sin sobrescritura, y conexiones Qt6 de elección A/B.

**Etapas posteriores**: pincel de retoque no destructivo para fotogramas,
interpolación temporal de correcciones y exportación con control de calidad
de movimiento. Ninguna se considera implementada en esta primera entrega.
