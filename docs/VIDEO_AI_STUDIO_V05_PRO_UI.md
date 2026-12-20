# MR. KIMBO Video AI Studio v0.5 — Pro Workspace (Qt6)

## Objetivo

Rediseño integral de la interfaz sin sustituir los motores verificados de la v0.4. El motor de eliminación de fondos CUDA/CPU, los filtros de máscara, la codificación WebM VP9/Opus, Real-ESRGAN Vulkan y la revisión del canal alfa permanecen funcionalmente iguales.

## Qué cambia

- Cabecera renovada con marca MR. KIMBO, versión y estado **real** de CUDA. El indicador comienza en «RTX sin comprobar» y únicamente cambia a «CUDA activo» cuando el botón de prueba devuelve una inferencia correcta. No afirma que CUDA esté activo solo por estar empaquetado.
- Nueva identidad visual oscura con color menta/turquesa, tarjetas separadas, tipografía jerárquica y controles amplios.
- Importación de archivo en una franja grande mediante arrastrar y soltar o botón. El nombre del video seleccionado se muestra compactamente; su ruta completa queda en la ayuda emergente, evitando que nombres japoneses largos deformen la ventana.
- Barra inferior de acciones **siempre visible** en «Quitar fondo»: Vista previa, Crear WebM y Comprobar RTX no desaparecen al hacer scroll.
- Zona de opciones avanzadas con scroll independiente y grupos de «Modelo y procesamiento» y «Refinamiento y estabilidad».
- Presets Anime/MMD incluidos. Se aplican **solo cuando se eligen**; iniciar la app no altera el preset de la v0.4.
- Guardado de hasta 20 presets personales a través de QSettings del usuario (no en Program Files ni en el ZIP). Los presets no almacenan rutas de videos, cuentas ni secretos. Nunca se sobrescribe un preset personal sin confirmación.
- Pestañas renovadas para upscaling y modelos, con acciones claramente delimitadas.
- Registro de operaciones plegable y accesible con un clic. Zoom existente 100%, 200%, 400% preservado.
- Atajos: Ctrl+O para importar video; Ctrl+1/2/3 para cambiar de pestaña.

## Presets incluidos

- Anime / MMD · equilibrado: antihalos suave, suavidad desactivada, temporal suave.
- Anime / MMD · cabello fino: sin retoques adicionales de máscara o halo.
- Anime / MMD · bordes suaves: suavidad y antihalos suave.
- Anime / MMD · escena estática: suavidad/antihalos suave, temporal alto en zonas quietas.
- Legado v0.3 · original: sin suavidad ni antihalos, temporal suave.

La configuración inicial de la v0.4 se mantiene. Para guardar una elección de modelo, resolución, FPS, borde y filtros pulsa «Guardar». El backend RTX/CPU sigue siendo un ajuste independiente del preset por seguridad.

## Prueba Windows recomendada

1. Deja la v0.4 en su carpeta y extrae el ZIP v0.5 completo en una carpeta diferente.
2. Abre el EXE sin instalar Python ni CUDA Toolkit.
3. Comprueba que Vista previa, Crear WebM y Comprobar RTX están siempre visibles, incluso desplazando los ajustes de máscaras.
4. Pulsa «Comprobar RTX» y confirma que el indicador cambia de **RTX sin comprobar** a **CUDA activo** solo tras una inferencia exitosa.
5. Selecciona «Anime/MMD · equilibrado» y confirma antihalos suave; ajusta manualmente la suavidad y comprueba que aparece «Ajustes manuales».
6. Guarda un preset personal, reinicia la aplicación y verifica que siga disponible.
7. Genera primero una vista previa; comprueba cabello/bordes al zoom 200 y 400 %.
8. Exporta un WebM con música y comprueba canal alfa y audio en OBS. El original no debería alterarse.
9. Comprueba Real-ESRGAN 2× en un clip pequeño y el módulo Modelos IA.

## Criterios para una versión estable

La compilación automática comprueba importaciones, UI Qt6 sin pantalla, presets, pruebas de PNG alfa, audio, motores y empaquetado Windows. Estas pruebas no sustituyen la validación con GPU RTX ni una exportación real completa en el equipo del usuario. Mantener la v0.4 disponible hasta concluir esa prueba.
