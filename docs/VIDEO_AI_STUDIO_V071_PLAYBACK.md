# MR. KIMBO Video AI Studio v0.7.1 — Reproducción y corte preciso

## Novedades

La v0.7.1 añade transporte de video y audio dentro del mismo visor Qt6 que ya
mostraba las miniaturas de la línea de tiempo. No cambia la eliminación de
fondos, Alpha Restoration, upscaling, presets ni los comandos de exportación.

- **▶ Reproducir / ⏸ Pausar**, también con **espacio**.
- **◀ 1 cuadro / 1 cuadro ▶**: navegar en saltos de 1/FPS desde el cursor.
- **Reproducir solo IN → OUT** (activado por defecto): al llegar al final del
  tramo, pausa automáticamente; vuelve a IN si intentas reproducir desde OUT.
- Desmarcar la casilla permite revisar el video completo.
- **Audio** con control de volumen local; el volumen de la exportación no cambia.
- El visor actual muestra los fotogramas del reproductor. Los clics en el
  filmstrip siguen permitiendo pedir un fotograma exacto por FFmpeg.
- Las funciones originales **Exportar fragmento**, quitar fondo, restaurar alfa
  y upscaling conservan los mismos parámetros y límites IN/OUT.

## Diseño de rendimiento y compatibilidad

- El transporte usa `PySide6.QtMultimedia.QMediaPlayer`, `QAudioOutput` y
  `QVideoSink`. No requiere volver a aplicar la IA para ver el original.
- El player y los trabajos de IA se detienen mutuamente: al exportar, el
  reproductor se pausa para evitar uso innecesario de recursos.
- El recorte definitivo lo hace FFmpeg, no QtMultimedia. La posición del
  reproductor depende de la precisión temporal del backend y del códec;
  usar el visor más la navegación por fotogramas como inspección, no como
  garantía de corte sin deriva en videos FPS variable.
- Algunos formatos WebM VP8/VP9 con transparencia pueden no reproducirse
  igual en todos los sistemas QtMultimedia. Si el reproductor falla, se
  mantiene la selección IN/OUT, las miniaturas y la exportación.
- La decodificación del video depende del soporte multimedia de Qt en
  Windows. El paquete debe probarse en una computadora real antes de
  considerarse versión estable.

## Verificación manual en Windows (sin reemplazar v0.7)

1. Extrae el ZIP portable v0.7.1 en otra carpeta. Conserva v0.7 y v0.6.
2. Importa un MP4 con audio: pulsa Play, Pausa y mueve el cursor.
3. Selecciona IN=2 s y OUT=6 s, reproduce: debe detenerse al final
   y volver a IN al pulsar Play otra vez.
4. Pulsa ◀/▶ 1 cuadro para elegir IN u OUT con precisión.
5. Cambia el volumen de la previsualización: no debe alterar el archivo.
6. Desactiva «Reproducir solo IN → OUT» y revisa el video completo.
7. Repite con un WebM transparente con sonido; si Qt no lo decodifica,
   comprueba que la línea de tiempo y exportación continúan funcionando.
8. Exporta fragmento y comprueba el resultado en OBS, incluidos audio, alfa
   y los límites del recorte. Verifica también que Quitar fondo y Upscaling
   siguen operando únicamente sobre la selección.

## Estado

La CI realiza pruebas de transporte y un arranque smoke de Qt6, pero no
reemplaza la validación audiovisual real en la PC del usuario.
