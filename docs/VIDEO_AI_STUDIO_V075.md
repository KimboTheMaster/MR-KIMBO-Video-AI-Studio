# MR. KIMBO Video AI Studio v0.7.5 · Crimson Wolf

Portable para Windows x64. Extrae el ZIP en una carpeta nueva y abre `MR_KIMBO_Video_AI_Studio_v075.exe`. `SHA256.txt` identifica el ZIP y `BUILD_INFO.json` registra la procedencia del ejecutable.

1. Importa tu video y ajusta el tramo IN–OUT.
2. Selecciona **Alerta OBS · Alta calidad** para usar 1080p, 30 FPS y VP9 de calidad alta. El modelo automático prioriza BiRefNet General si lo tienes instalado. El preset incluye fundidos de entrada y salida de 0,6 segundos con audio.
3. Exporta el WebM. Usa **Reproducir WebM** para revisarlo sobre negro o blanco, con búsqueda, volumen y bucle. Studio prepara las vistas temporales al elegir cada fondo.
4. En OBS, agrega el WebM como fuente multimedia. Activa el bucle solo si la alerta debe repetirse.

Studio puede reutilizar durante 30 segundos la sesión CUDA de la última exportación correcta si coinciden el modelo y el motor y queda margen de memoria gráfica. Precision Matting sigue siendo experimental, desactivado por defecto y disponible para la vista previa.
