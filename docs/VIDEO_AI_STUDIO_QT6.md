# Video AI Studio — primer frontend Qt6 (rama experimental)

## Estado
- Ya existe una ventana real construida con PySide6, con tema oscuro, arrastrar/soltar, pestañas para quitar fondo, upscaling y modelos.
- El visor integra los PNG *antes/después* que producen los motores.
- Las tareas usan QThread para mantener la interfaz libre; Cancelar solicita detención a los motores sin modificar los archivos originales.
- Se ejecutó una prueba de arranque de Qt6 sin interfaz física con GitHub Actions (`QT_QPA_PLATFORM=offscreen`) y se capturó una pantalla. También pasaron las 27 pruebas automáticas del motor en Linux.
- El empaquetado Windows Qt6 + CUDA + Real-ESRGAN se prueba en el workflow `build-video-ai-studio-qt6.yml`.

## Precauciones
La interfaz moderna **todavía no es la versión estable**, y la captura del entorno Linux no sustituye una prueba interactiva en Windows con un video real. El flujo CUDA/CPU y Real-ESRGAN vienen de los módulos ya probados, pero debemos verificar controles, diálogos, cancelación y visor dentro del ejecutable Qt6 en Windows.

## Organización
- `tools/bg-remover/studio_qt.py`: frontend Qt6.
- `tools/bg-remover/app.py`: backend principal y frontend Tkinter anterior, intacto en lo esencial.
- `tools/bg-remover/upscale_video.py`: procesamiento Real-ESRGAN Vulkan.
- `tools/bg-remover/studio_compare.py`: salida de comparación de fotogramas.
- `tools/bg-remover/studio_metrics.py`: FPS de procesamiento/ETA.

No instalar Python ni CUDA Toolkit en la PC del usuario: la versión portable empaqueta dependencias. Para probar Qt6 utilizar una carpeta separada de la v0.1.7 y v0.2 Tkinter.
