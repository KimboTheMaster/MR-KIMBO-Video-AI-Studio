# MR. KIMBO Video AI Studio v0.3 — Revisión posterior (Qt6)

Este cambio parte de la edición Qt6 que ya permite quitar fondos con RTX/CPU y
mejorar videos con Real-ESRGAN Vulkan. La rama v0.1.7 y las versiones previas no se modifican.

## Nuevo flujo

1. Selecciona un video en la interfaz Qt6.
2. Usa **Vista previa** para revisar el recorte antes de procesar el archivo completo.
3. Exporta un WebM transparente (o MP4 mejorado sin alfa).
4. Tras la exportación, el programa consulta el video generado y extrae muestras de
   aproximadamente 10%, 46% y 76% de su duración.
5. Si hay alfa VP8/VP9, lo decodifica explícitamente mediante libvpx/libvpx-vp9.
6. Registra cuántas muestras contienen píxeles transparentes y muestra una comparación
   del video original con el resultado sobre tablero de transparencia.
7. Puedes abrir el archivo resultante mediante **Abrir video exportado**.

## Interpretar el diagnóstico

- **ALFA REAL EN VIDEO: 3/3**: las tres muestras inspeccionadas contienen al menos
  algunos píxeles transparentes. NO significa que todos los fotogramas del video
  sean perfectos; es una prueba de muestreo y debe complementarse con OBS.
- **ALFA REAL EN VIDEO: 0/3**: el video declara alfa en metadatos, pero las
  muestras no muestran píxeles transparentes. Es una advertencia, no una
  confirmación definitiva de fallo: puede haber momentos con fondo completo.
- **SALIDA OPACA**: si el original no tenía alfa y se usó solamente upscaling,
  un MP4 sin transparencia es el comportamiento esperado.

El video original y los exportados NO se modifican durante la revisión; los
PNG `_REVISION.png` se guardan con nombres únicos.

## Pruebas

- Validación real con videos sintéticos VP8 y VP9 alfa, MP4 normal, audio y
  cancelación sin corrupción de salida.
- Pruebas de UI Qt6 de carga de comparación y activación del botón de salida.
- Compilación portable Windows conserva ONNX Runtime CUDA, Real-ESRGAN Vulkan,
  la biblioteca de modelos y el ejecutable sin instalar Python.

## Todavía pendiente para 1.0

Validar en Windows con videos reales y en OBS: movimientos rápidos, cabello,
fotogramas intermedios, sincronización de música y estabilidad en clips largos.
Las métricas de muestreo NO sustituyen una prueba completa de video.

**Importante:** si OBS muestra un fondo mientras existen fuentes Media e Image,
oculta temporalmente Image y otras fuentes; solo así puedes distinguir un
fondo que viene del WebM frente a un fondo añadido por la escena.
