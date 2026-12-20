# MR. KIMBO Background Remover (Windows portable, v0.1.6 beta)

Aplicación local para crear videos **WebM VP9 con transparencia real y audio Opus**, preparada especialmente para anime / MMD y con modelos alternativos para personas y otros objetos. No exige que el usuario instale Python: el ZIP compilado incluye el runtime.

## NUEVO: Mejorar resolución de video con IA (v0.1.6 experimental)
- Botón **Mejorar resolución IA**: abre el editor Real-ESRGAN (2x/3x/4x) con selector de modelo y prueba de un fotograma.
- **Anime / MMD (video)**: `realesr-animevideov3`; **Anime / ilustración**: `realesrgan-x4plus-anime`; **General**: `realesrgan-x4plus`.
- Motor **Real-ESRGAN-ncnn-vulkan oficial** empaquetado en el ZIP junto con modelos. No hay instalación de Python o PyTorch, aunque sí se requiere GPU compatible con Vulkan.
- Video normal → MP4 H.264 + AAC; WebM transparente → VP9 alfa + Opus. Mantiene fuente intacta.
- La beta utiliza PNG temporales y tiene límite 4K de salida; pueden requerirse muchos GB de almacenamiento. **No es equivalente a restaurar perfectamente detalles inexistentes.**
- [Guía de uso, advertencias y transparencia](UPSCALING.md).
- Edición experimental en rama separada `feature/bg-remover-upscaling`. Seguimiento [issue #5](https://github.com/KimboTheMaster/MR-KIMBO-FX/issues/5). La interfaz Qt6 queda en issue #4.

## Modelos recomendados (v0.1.4)
- **Anime/MMD**: `isnet-anime` **integrado offline**, no se descarga.
- **Detalles / objetos / pelo**: `birefnet-general-lite`, opcional.
- **Personas reales**: `u2net_human_seg`, opcional.
- **Uso general / alternativa**: `isnet-general-use`, opcional.

Solo estos cuatro modelos aparecen para no instalar todos. Los demás quedan fuera del gestor por ahora.

### Cómo instalar modelos opcionales
1. Ejecutar el EXE portable y pulsar **Gestionar modelos IA**.
2. Revisar la descripción y el estado (incluido / instalado / no descargado).
3. Pulsar **Descargar** junto al modelo deseado, y esperar la verificación de integridad.
4. Si GitHub está bloqueado por el DNS o el antivirus, pulsar **Importar .onnx** y elegir un archivo obtenido de la fuente oficial; la aplicación solo acepta el checksum esperado del modelo.
5. Los modelos descargados quedan en `%LOCALAPPDATA%\MR_KIMBO_BG_Remover\model-cache\models\<modelo>\`, así permanecen al actualizar el ZIP del programa. `isnet-anime` sigue en la carpeta portable.

**No hay descargas automáticas de modelos desconocidos**: seleccionar un modelo no instalado muestra un aviso en lugar de descargarlo. El usuario decide cuáles instalar. El gestor muestra porcentaje si el servidor informa el tamaño; una descarga se puede cancelar. Las URL y los checksums MD5 provienen de las sesiones oficiales de `rembg`. Nunca se necesita desactivar Kaspersky.

**isnet-anime está incluido dentro del ZIP portable**: no necesita conexión a GitHub. Los otros modelos son opcionales y requieren que pulses Descargar en el gestor, o Importar .onnx. El video y su música nunca se suben a Internet.

## Uso (sin instalar Python)
1. Abre **Actions** en la rama `feature/mr-kimbo-bg-remover-portable`, workflow **MR KIMBO BG Remover - Windows Portable**.
2. Descarga el artefacto **MR-KIMBO-BG-Remover-Portable** del último build exitoso.
3. Descomprime **todo** el ZIP y ejecuta `MR_KIMBO_BG_Remover.exe` dentro de la carpeta extraída.
4. Opcional: pulsa **Gestionar modelos IA** para instalar un modelo adicional. Selecciona video, modelo, calidad (1080 / 1440 / original), FPS (30/60) y pulsa **Vista previa**.
5. Si el borde de los personajes es aceptable, pulsa **Crear WebM**. El audio se conserva en el archivo .webm y la transparencia se incorpora como canal alfa real.
6. En OBS: Fuente multimedia > archivo local > .webm. **No activar chroma key.**

**Importante:** la aplicación viene con `model-cache` que contiene `isnet-anime.onnx`. Extrae el ZIP completo y conserva esta carpeta junto al ejecutable. Otros modelos requieren conexión o importación manual verificada. No está firmado digitalmente, así que Windows SmartScreen podría pedir confirmación. Inspecciona el código y el resultado de tu antivirus; no desactives tu protección.

### Aceleración NVIDIA RTX (v0.1.5 beta)
La aplicación ahora permite elegir **Automático (RTX / CPU)**, **NVIDIA RTX (CUDA)** o **CPU (compatible)**. En la ventana principal encontrarás **Probar RTX**, que intenta una inferencia real con el modelo seleccionado y registra el resultado. Si CUDA/cuDNN no se cargan, vuelve a CPU en lugar de detener la conversión.

**Dos ediciones separadas:** la versión **Windows Portable** sigue siendo CPU (estable); la versión **Windows RTX Experimental** añade ONNX Runtime GPU 1.23.2 (CUDA 12, cuDNN 9) y copia sus DLL al ZIP. En teoría no es necesario instalar Python, CUDA Toolkit ni cuDNN en la PC, pero necesitas controlador NVIDIA compatible. En GitHub Actions no hay RTX física; **el rendimiento y la activación real CUDA deberán probarse en un PC con NVIDIA**. No asegures aceleración basándote solo en la lista de proveedores: la interfaz realiza una inferencia de prueba y muestra el modo final.

**Importante:** CUDA acelera la inferencia de IA (la máscara de cada fotograma), pero la exportación VP9 con alfa y Opus aún se realiza con CPU mediante libvpx/FFmpeg. El procesamiento MMD 1440p60 podría seguir limitado por la codificación CPU; medir el tiempo total de exportación, no solo la prueba CUDA.

Si falta una DLL o la GPU falla, lee las líneas de diagnóstico del programa. No desactives Kaspersky ni instales paquetes desconocidos. Si es necesario, usa **CPU (compatible)**.

La calidad de la máscara, halos y parpadeos sigue siendo materia de la etapa posterior. 1440p **no implica** que el detalle de la máscara de IA llegue a 1440p: es el tamaño del video exportado.

### Requisitos de la compilación (solo desarrolladores)
En GitHub Actions se usa Windows + Python 3.12 + PyInstaller en modo onedir, compilando la distribución. En el PC del usuario no se requiere Python. El código fuente está en `app.py`. No se incluyen archivos de video privados en GitHub.

Dependencias de terceros: [rembg](https://github.com/danielgatis/rembg), [FFmpeg](https://ffmpeg.org/), ONNX Runtime, Pillow, NumPy, PyInstaller. Consultar las licencias de sus respectivos proyectos.

### Seguridad de los archivos y control de calidad
- Nunca sobrescribe el video original ni una exportación anterior. Si existe `_SIN_FONDO.webm`, guarda `_SIN_FONDO (2).webm`, y así sucesivamente.
- Genera primero un archivo temporal y lo valida antes de moverlo al nombre definitivo.
- Verifica que exista `alpha_mode` de VP9 y decodifica un cuadro con `libvpx-vp9` para comprobar que el canal RGBA se puede leer. Los reproductores que ignoran alfa pueden mostrar colores residuales; **OBS Media Source** sí funcionó en las pruebas del usuario.
- Si se cancela o hay un error se intenta eliminar el archivo temporal sin modificar exportaciones previas. Los procesos FFmpeg corren ocultos en Windows, sin ventanas CMD.
- **Prueba automática nueva:** crea un mini-WebM con audio Opus y píxeles transparentes/opacos; lo decodifica para verificar alfa real. GitHub Actions exige que pase antes de empaquetar el EXE.
- Aún falta verificar una exportación completa de la versión 0.1.3 en la PC Windows del usuario. En caso de error, guardar el log `_BG_REMOVER_LOG.txt` y reportarlo.

### Hoja de ruta
1. [En desarrollo] Estabilidad, validación, pruebas del WebM y cancelación.
2. [En pruebas] Edición RTX experimental con inferencia CUDA y fallback CPU; pendiente validación real en RTX.
3. Calidad de segmentación y refinamiento de bordes/cabello para anime/MMD.
4. Interfaz moderna Qt6/PySide6, tema oscuro y reproductor con transparencia, seguida de pruebas portable en Windows. Seguimiento: https://github.com/KimboTheMaster/MR-KIMBO-FX/issues/4.
