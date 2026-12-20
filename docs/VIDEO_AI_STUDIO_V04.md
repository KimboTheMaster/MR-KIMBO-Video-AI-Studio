# MR. KIMBO Video AI Studio v0.4 — Ajustes de cabello, bordes y antiparpadeo

**Estado:** primera beta Qt6. Rama independiente de la versión v0.3; no reemplaza videos exportados anteriores.

## Nuevos ajustes en «Quitar fondo»

| Control | Nivel 0 | Nivel 1 | Nivel 2 |
| --- | --- | --- | --- |
| Suavidad de máscara | Original, sin filtro | Suave | Más suave |
| Corregir halos | Desactivado | Antihalos suave | Antihalos mayor |
| Antiparpadeo | Desactivada | Suave, como v0.3 | Mayor en zonas quietas |

La configuración inicial deja el suavizado de alfa y el antihalos **desactivados** y el antiparpadeo en **Suave**, equivalente al comportamiento anterior. Se pueden cambiar independientemente para vista previa y exportación. Las opciones de borde ±1 px se conservan.

**Antihalos:** corrige el RGB de zonas semitransparentes cuando encuentra al menos dos píxeles sólidos cercanos; no recorta el canal alfa ni rellena mechones sin soporte opaco. El efecto puede no mejorar halos ya presentes en todos los colores originales, y el nivel alto puede alterar algunos detalles en bordes complejos.

**Suavidad alfa:** suaviza solo píxeles parcialmente transparentes *junto* a una región sólida, sin cambiar los píxeles completamente opacos, los completamente transparentes ni los mechones aislados. Más no siempre significa mejor: para orejas/cabello empieza por nivel 0 o 1.

**Antiparpadeo:** mezcla la máscara del cuadro anterior (12% al nivel 1; 22% al nivel 2) únicamente en áreas casi estáticas. El nivel 2 detecta cambios de escena grandes y suspende la mezcla. No es flujo óptico ni mejora máscaras de sujetos en movimiento rápido; en esos casos pueden persistir parpadeos y, con parámetros elevados, se pueden producir estelas.

## Zoom para revisar cabello

En «Vista previa / Resultado real» selecciona «Ajustar a ventana», «100%», «200%» o «400%». En los zooms altos puedes desplazar la imagen horizontal y verticalmente. Se amplía la representación visual del PNG; **no aumenta la resolución del video**. Usa este control para comparar orejas, mechones finos y halos en píxeles sin necesidad de procesar otro video.

## Prueba de calidad recomendada

1. Mantén v0.3 como copia segura. Descomprime v0.4 en carpeta nueva, sin mezclar DLL.
2. Escoge un video anime/MMD que ya conozcas.
3. Deja suavidad 0, antihalos 0 y temporal 1; pulsa **Vista previa** a los 4.5 s.
4. Repite la vista previa con antihalos 1 y suavidad 1. Inspecciona cabello, orejas y bordes de la ropa en los PNG de comparación.
5. Si te convence, crea un WebM corto usando la misma configuración. Comprueba audio, movimiento y transparencia en OBS sobre al menos dos colores sólidos.
6. Para reducir parpadeo con la cámara quieta, prueba temporal 2. Compara también durante movimientos rápidos; si aparecen estelas, regresa a 1 o 0.
7. No atribuyas a «ALFA REAL 3/3» una garantía de ausencia de halos o parpadeos en todos los cuadros: solo comprueba píxeles alfa en tres muestras.

## Validaciones automáticas

- Modo original sin cambio de color/alpha y mismo efecto temporal 0.88/0.12 de v0.3.
- No alterar el video fuente.
- No reemplazar los RGB de un mechón aislado aun con antihalos fuerte.
- No modificar el alfa de mechones aislados aun con suavidad alta.
- Evitar estelas en áreas con movimiento y detener mezcla ante cambios abruptos de escena.
- Rechazar niveles inválidos y dimensiones incompatibles sin bloquear la interfaz.
- Verificar que los niveles elegidos por Qt6 llegan al módulo de extracción y exportación.
- Repetir pruebas previas WebM alfa VP8/VP9, MP4, música, vista previa, UPCALING, Qt6 y CUDA empaquetado.

## Limitaciones

El render final VP9 puede seguir tardando mucho con CPU. Estos ajustes opcionales consumen CPU adicional al activarse y **no aceleran** la inferencia CUDA ni el upscaling Vulkan. Antes de declarar la v1.0 estable faltan pruebas de larga duración, cabello en movimiento, sincronización del audio, estabilidad de GPU y consumo de memoria.
