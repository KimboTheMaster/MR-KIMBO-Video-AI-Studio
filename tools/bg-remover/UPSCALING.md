# MR. KIMBO Video AI Studio v0.7.9 · Crimson Wolf

## Ampliar un MMD

1. Extrae el portable completo en una carpeta nueva y abre `MR_KIMBO_Video_AI_Studio_v079.exe`. Conserva las carpetas que acompañan al programa.
2. Importa el video y entra en **Upscaling**. El perfil **MMD / Anime HD** usa AnimeVideo v3, 80 % de IA y 20 % de Lanczos. Parte de 2×, FPS originales y calidad Alta.
3. Elige un punto en la línea de tiempo y pulsa **Comparar detalle**. La vista previa se guarda en PNG junto al video. El visor compara la ampliación convencional a la izquierda con el resultado previo a la compresión a la derecha. Con 0 % de IA, la izquierda muestra los píxeles del original ampliados sin interpolación.
4. Arrastra el divisor o mueve las flechas del teclado. Usa la rueda o el menú de zoom. Arrastra la imagen ampliada para cambiar de zona. El doble clic vuelve al centro. Prueba con ojos, mechones y adornos. Si cambias los ajustes vuelve a pulsar **Comparar detalle**.
5. Elige la resolución y pulsa **Mejorar video**. Para trabajar solo con una parte, marca IN y OUT antes de exportar. El resultado se guarda junto al original con el sufijo `_MEJORADO` y su escala o resolución. Los archivos existentes se conservan.

## Elegir los ajustes

- **Intensidad** admite valores del 0 al 100 %. Fidelidad conserva la mezcla anterior del 35 %. Si la IA cambia una expresión o una textura, reduce el valor. Con 0 % se omite el motor Vulkan.
- **Limpiar artefactos de compresión** suaviza pequeñas discontinuidades antes de ampliar. Puede suavizar textura fina. Prueba primero sin este filtro.
- **Nitidez adaptativa** realza el contraste de luminancia y limita cada canal al rango de los píxeles vecinos.
- **Estabilizar detalles entre cuadros** combina parte del detalle generado en el cuadro anterior con el actual solo en zonas similares. Reduce la mezcla donde cambian el color o el alfa y la interrumpe ante cambios globales fuertes. No interpola FPS ni sigue objetos. Para juzgar el movimiento exporta un tramo corto.
- Los tres controles son opcionales y comienzan desactivados. La máscara de un WebM transparente se amplía aparte mediante interpolación bicúbica.
- Hay factores 2×, 3× y 4× y destinos de 1080p, 1440p y 2160p. Para video vertical se fija el lado corto. La proporción se conserva con redondeo a dimensiones pares. Por ejemplo, 720p a 1080p utiliza inferencia 2× y luego ajusta la salida con Lanczos. Se admite hasta 4×, 3840 píxeles en el lado largo y 8.294.400 píxeles de salida.
- **Alta**, **Compacta** y **Máxima** ajustan la compresión según la escena. Usan CRF 19, 23 y 16 para MP4 o 26, 32 y 21 para WebM, respectivamente. El peso exacto depende del contenido.

## Motores incluidos

| Modelo | Uso sugerido |
| --- | --- |
| Anime / MMD (video) | AnimeVideo v3 para movimiento, con 2×, 3× y 4× nativos |
| Real-CUGAN SE · Anime | Variante conservadora para líneas de anime |
| Real-CUGAN SE · Ruido alto | Variante de reducción de ruido fuerte para fuentes comprimidas. Revisa las texturas |
| Anime / ilustración | Real-ESRGAN x4plus-anime para dibujos, con inferencia 4× |
| Videos reales / general | Real-ESRGAN x4plus para imagen general, con inferencia 4× |

Los modelos nativos 4× pueden necesitar más memoria y tiempo incluso con salida a 2×. Si el intermedio supera 16.777.216 píxeles, elige AnimeVideo o Real-CUGAN. La IA usa Vulkan en este módulo. El indicador CUDA corresponde al motor de eliminación de fondos.

## Formato y límites

El procesamiento es local. Para ahorrar espacio se procesan lotes de hasta 24 fotogramas y se envían al codificador en orden. Un MP4 usa H.264 y AAC. Un WebM VP8 o VP9 con transparencia declarada se exporta como VP9 con alfa y Opus. Se utiliza la primera pista de audio si la hay. Los FPS de salida son constantes. El formato de color es SDR BT.709 de rango limitado. El escalador rechaza fuentes identificadas como HDR o BT.2020. La IA puede reconstruir formas distintas de las originales.

## Atribución y procedencia

- [Real-ESRGAN ncnn Vulkan](https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan). Se conserva la licencia en `upscale_engine`.
- [Real-CUGAN ncnn Vulkan para Windows, edición 20220728](https://github.com/nihui/realcugan-ncnn-vulkan/releases/tag/20220728) y [modelos Real-CUGAN de bilibili](https://github.com/bilibili/ailab/tree/main/Real-CUGAN). Se incluyen las licencias, el ejecutable, su biblioteca y los pesos SE conservative y denoise3x para 2×, 3× y 4× en `upscale_engine/realcugan`. SHA-256 del archivo original descargado, calculado localmente, `c6e08d46c11704b1e3a1ada9ddd591cb5005f52f132136c8633ba25def400e01`.
- Las demás licencias y avisos de terceros se conservan en el portable.
