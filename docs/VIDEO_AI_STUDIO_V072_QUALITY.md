# MR. KIMBO Video AI Studio v0.7.2 — Quality Edition (desarrollo)

Base: v0.7.1 Timeline Playback (sin modificar esa rama ni el portable instalado).

## Primera entrega de código

- **Limpieza verde** (desactivado por defecto): opción suave / fuerte para
  corregir el exceso de verde en bordes semitransparentes al detectar fondo
  verde real. Se aplica después de la inferencia de ISNet/BiRefNet. La máscara
  alfa y el color de la zona opaca se mantienen **exactamente iguales**.
  Protección conservadora contra modificar pelo aislado sin interior sólido.
  En prendas verdes parcialmente transparentes aún podría afectar el color:
  evaluar siempre una muestra y apagar si produce pérdida cromática.
- **Calidad WebM VP9**: Equilibrada CRF 26 (= v0.7.1), Alta calidad CRF 22,
  Máxima calidad CRF 18. Un CRF inferior suele producir un archivo más grande
  y aumentar el tiempo de compresión, pero no inventa detalles perdidos por la
  IA ni arregla por sí solo una mala segmentación.
- **Presets compatibles**: se migran en memoria los 7 campos antiguos a
  9 añadiendo limpieza verde apagada y CRF 26, conservando opciones anteriores.
- No se cambia CUDA, cuDNN, Real-ESRGAN, reproducción, IN/OUT, audio,
  selección de modelo ni codificación VP9+Opus original.

## Pruebas necesarias

1. Probar con fragmento 3–5 segundos de un MMD con fondo verde: limpieza
   apagada y suave. Comparar sobre fondos negro, blanco y magenta.
2. Revisar cabello fino, ropa verde, accesorios, dedos y sombras transparentes;
   si la limpieza altera colores legítimos, desactivarla.
3. Probar con fondo azul/escenario normal: la limpieza opcional no debe tocarlo.
4. Exportar con CRF 26 y 22 el mismo tramo; confirmar alfa y audio en OBS,
   comprobar mejora visual versus tamaño y velocidad. CRF 18 es alternativa
   de máximo bitrate, no necesario por defecto.
5. Verificar que los presets guardados por v0.7.1 aún cargan correctamente.
6. Verificar que Play/Pausa y selección IN/OUT siguen funcionando.

## Compilación y GitHub

La rama v0.7.2 contiene cambios de fuente y pruebas. Los tests de Ubuntu
**no publican ningún artefacto** y no necesitan modelos de IA/RTX.
No crear un paquete final ni declararlo listo hasta que las pruebas de código,
la compilación Windows y la comprobación visual real sean satisfactorias.
La cuota de almacenamiento de GitHub Actions no obliga a interrumpir el
trabajo en código. Publicación futura separada sin reemplazar v0.7.1.


## Transiciones Fade In / Fade Out (configuración predeterminada)

- **Tipo:** Transparente. La exportación de Quitar fondo multiplica únicamente
  el alfa RGBA, nunca hace un desvanecimiento hacia negro.
- **Fade In:** activado. **Fade Out:** activado. **Duración:** 0.6 segundos
  por extremo. En fragmentos breves se limita cada extremo a la mitad de la
  duración, para no superponer dos curvas.
- **Audio:** atenuación de entrada/salida activada (FFmpeg `afade`, sobre
  tiempo local del fragmento), preservando el códec Opus. Sin audio, el video
  sigue siendo exportable. No modifica el origen.
- **Panel Qt6:** Transiciones / Fade transparente, con dos casillas de entrada
  y salida, duración y audio. Los botones **Ver entrada** / **Ver salida**
  ejecutan una Vista previa IA en el fotograma correspondiente del recorte
  IN/OUT, con el efecto aplicado al alfa real.
- **Play/Pausa:** el visor normal sigue reproduciendo el video original, con
  la curva temporal de opacidad y volumen para comprobar el tiempo del
  efecto sin ejecutar inferencia completa en vivo. **No representa una
  segmentación de IA continua**. La vista previa IA sí procesa el fotograma
  elegido con la máscara.
- **Alcance inicial de esta versión:** la exportación `Crear WebM + música`
  y su `Vista previa` aplican Fade In/Out. `Exportar fragmento` (corte
  puro), `Alpha Restoration` y `Upscaling` siguen con el comportamiento
  anterior, sin transiciones implícitas ni sorpresas. La v0.7.1 no se altera.
- **Compatibilidad:** los parámetros internos para pipelines existentes
  mantienen fades desactivados por defecto; la GUI v0.7.2 selecciona
  explícitamente la configuración inicial solicitada.
- **Comprobación:** revisar el primer fotograma, mitad y final del video
  exportado con un decodificador `libvpx-vp9` que preserve alfa. Revisar el
  audio con señal de prueba y comprobar el rango IN/OUT. Comparar en OBS
  sobre negro, blanco y checkerboard para descartar bordes negros.
