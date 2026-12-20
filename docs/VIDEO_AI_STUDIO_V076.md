# MR. KIMBO Video AI Studio v0.7.6 · Crimson Wolf

Extrae el portable completo en una carpeta nueva y abre `MR_KIMBO_Video_AI_Studio_v076.exe`. El `SHA256.txt` que acompaña el ZIP permite comprobar su integridad. `BUILD_INFO.json` identifica el código y las dependencias del portable.

- **Transparencia** indica si las muestras decodificadas del WebM muestran píxeles transparentes. Puedes revisarlo sobre negro o blanco con **Reproducir WebM**.
- Si cancelas el recorte o se agota el espacio durante la exportación, Studio descarta el WebM temporal. Puedes seguir abriendo el último resultado para ese video y reintentar con los mismos ajustes.
- Si queda poca VRAM al iniciar, Studio avisa y utiliza la CPU. Si un recorte iniciado en **GPU** se queda sin VRAM, puedes liberar memoria gráfica o reintentar con **Automático (RTX / CPU)**.
- Tus presets personales de v0.7.5 se leen desde la misma configuración de Windows. Precision Matting sigue siendo una opción experimental de vista previa y se inicia desactivada.

Para preparar una alerta, ajusta IN–OUT y exporta con **Alerta OBS · Alta calidad**. Carga el WebM como fuente multimedia local en OBS.
