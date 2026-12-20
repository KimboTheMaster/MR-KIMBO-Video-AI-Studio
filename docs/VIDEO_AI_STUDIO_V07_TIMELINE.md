# MR. KIMBO Video AI Studio v0.7 — Timeline Editor

## Nueva función: recorte visual IN / OUT

La v0.7 incorpora una línea de tiempo bajo el monitor de revisión, con
miniaturas obtenidas del video real, dos manijas menta y un cabezal naranja.

- **IN** indica dónde empieza el segmento.
- **OUT** indica dónde termina.
- El rango elegido se muestra en HH:MM:SS.mmm junto con su duración.
- Arrastra las manijas o introduce segundos exactos en los campos IN/OUT.
- Haz clic en el filmstrip para mover el cursor y consultar una miniatura
  representativa. La miniatura es una referencia visual, no reproducción
  continua cuadro a cuadro. Si necesitas precisión, usa los campos numéricos.
- **Marcar IN** y **Marcar OUT** usan la posición actual del cursor.
- **Todo el video** restablece el rango completo.
- Atajos **I** y **O** para marcar IN/OUT (con la ventana activa).
- **Exportar fragmento** crea un archivo independiente sin aplicar IA.
- Si marcas un rango antes de pulsar «Crear WebM», «Exportar WebM refinado»
  o «Mejorar video», solamente se procesará la selección.

El panel funciona en las tres pestañas y no cambia automáticamente los
presets de recorte alfa, CUDA ni los ajustes de Real-ESRGAN.

## Seguridad / calidad

- FFmpeg es el ejecutable incluido en el portable, sin ventanas CMD.
- Clips transparentes WebM VP8/VP9: decodificador explícito libvpx/libvpx-vp9,
  salida VP9 con alpha_mode y audio Opus. No aplicar chroma key en OBS.
- Clips opacos: salida MP4/H.264 + audio AAC.
- Se recodifica el video en «Exportar fragmento» para evitar cortes aproximados
  por keyframe. No promete pérdida cero: cada recodificación puede alterar
  ligeramente el color, el alfa y la calidad.
- Los puntos IN/OUT se expresan en segundos y se ajustan al FPS informado por
  el video. Para videos de FPS variable la precisión puede depender del
  decoder/encoder, por lo que conviene revisar cortes rápidos en OBS.
- La pista de audio se busca desde el mismo IN y se limita al OUT. La
  sincronía es aproximada a la precisión de un cuadro y los límites del códec.
- El clip original, el alfa, la música y exportaciones previas no se sobrescriben.
- Si se cancela, se elimina la salida incompleta; archivos originales intactos.
- La selección NO implica actualizar las vistas previas de IA existentes
  hasta que el usuario mueva el cursor: el clic sobre la pista actualiza los
  segundos de vista previa para los tres modos.
- Las miniaturas están limitadas a 11 cuadros de resolución reducida para no
  saturar memoria. Se generan en un hilo aparte; no se suben a Internet.

## Cómo probar en Windows

1. Conserva la v0.6 en su propia carpeta. Extrae completamente la v0.7.
2. Selecciona el video MMD que ya usaste y confirma que aparecen miniaturas
   reales en la franja inferior.
3. Arrastra IN al segundo 2 y OUT al segundo 7; comprueba la duración de 5 s.
4. Pulsa «Exportar fragmento», impórtalo en OBS y verifica música y transparencia.
5. Repite con un video MP4 sin canal alfa; debe obtenerse un MP4 con audio.
6. Selecciona un rango y pulsa «Exportar WebM refinado»: confirma que Alpha
   Restoration NO recalcula el fondo y que la duración sigue el rango marcado.
7. Si usas «Quitar fondo» o «Upscaling», esos motores también deben respetar
   IN/OUT, sin producir fotogramas anteriores/posteriores.
8. Comprueba archivos de origen intactos, botón Cancelar y barrido de miniaturas
   en una PC sin CUDA para comprobar que el editor se inicia igualmente.
9. Aumenta la calidad posteriormente comparando el resultado final en OBS sobre
   fondo blanco y negro; los bordes finos son más sensibles a reencoding.

## Limitaciones de la primera beta

Aún no hay reproducción continua dentro de la línea de tiempo ni pistas de
audio con forma de onda. El usuario puede seleccionar rangos y ver miniaturas,
pero la edición multiclip y los efectos de transición serán etapas aparte.
La revisión del corte sobre audio/movimiento real debe hacerse en OBS o en un
reproductor compatible.
