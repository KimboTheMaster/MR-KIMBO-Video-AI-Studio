# MR. KIMBO Video AI Studio v0.6 — Alpha Restoration + Premium UI

**Rama experimental:** feature/video-ai-studio-v0.6-alpha-premium. **Base:** v0.5 Pro Workspace, sin tocar.

## A. Plan técnico exacto

| Hito | Módulo | Entrega |
|---|---|---|
| 0. Respaldo | GitHub | Rama independiente basada en v0.5 |
| 1. Alfa existente | studio_alpha_restore.py | Detectar y decodificar VP8/VP9 alfa real con libvpx |
| 2. Máscara | refine_existing + studio_matte | Preservación opcional alfa exacta, antihalos de RGB, limpieza de residuos, suavidad y temporal |
| 3. Vista previa | preview + studio_compare | PNG antes/después y máscara alfa en escala de grises |
| 4. Exportación | export + FFmpeg | WebM VP9 alfa + Opus original, salida nueva, cancelar con limpieza |
| 5. Premium UI | studio_qt.py + studio_theme.py | Cuarta pestaña, presets Filmora, estados, visor alfa, zoom y acciones fijas |
| 6. QA | tests/test_alpha_v06.py + Actions | Videos sintéticos VP8/VP9 con audio, pruebas de GUI Qt6 y Windows portable |
| 7. Validación real | OBS | Cabello, accesorios, sincronización, máscara y rendimiento en RTX |

### Límites técnicos y seguros

- Por defecto «Conservar alfa original» significa que no se modifica el canal alfa durante el procesamiento de fotogramas. La recompresión VP9 puede introducir variaciones pequeñas.
- La corrección de halos modifica RGB del borde cercano a colores opacos. **No reconstruye cabello, manos ni detalles que Filmora ya eliminó.**
- La suavidad, la estabilidad temporal y la limpieza de residuos quedan deshabilitadas cuando se preserva la máscara. Si el usuario quiere modificar alfa, debe desactivar ese control.
- La limpieza agresiva puede borrar detalles aislados: está desactivada por defecto.
- Una imagen previa estática no permite verificar antiparpadeo: se debe probar el video en movimiento.
- Compatibilidad inicial: WebM VP8/VP9 con alpha_mode=1. MOV/ProRes 4444 y reconstrucción generativa quedan para versiones posteriores.
- Los videos y rutas permanecen en el equipo; la conversión no requiere servidor ni Python instalado por separado.
- Ninguna salida sobrescribe el original ni un video procesado anteriormente.

## B. Mockup textual completo

    ┌─────────────────────────────────────────────────────────────────────────────────────┐
    │ [MK] VIDEO AI STUDIO                           v0.6 ALPHA PREMIUM                  │
    │      MR. KIMBO / CREATOR TOOLS     [RTX CUDA]  [ALFA VP9]  [100 % LOCAL]            │
    ├─────────────────────────────────────────────────────────────────────────────────────┤
    │ [+]  IMPORTAR VIDEO                  Arrastra tu WebM o elige archivo              │
    ├─────────────────────────────────────────────────────────────────────────────────────┤
    │ QUITAR FONDO | ✦ REFINAR TRANSPARENCIA | MEJORAR RESOLUCIÓN | MODELOS IA            │
    ├────────────────────────────┬────────────────────────────────────────────────────────┤
    │ RESTORATION LAB            │    MONITOR DE REVISIÓN                                 │
    │                            │    [Antes/Después ▼] [Máscara alfa] [Zoom 200% ▼]       │
    │ Preset                     │                                                        │
    │ [Filmora · manual ▼]       │    ┌───────────────────┬─────────────────────────┐     │
    │                            │    │ ALFA ORIGINAL     │  RESULTADO RESTAURADO   │     │
    │ [✓] Conservar máscara      │    │                   │                         │     │
    │                            │    │ Personajes        │  Personajes y cabello   │     │
    │ Antihalos    [Suave ▼]     │    │                   │                         │     │
    │ Suavidad     [Bloqueado]   │    └───────────────────┴─────────────────────────┘     │
    │ Estabilidad  [Bloqueado]   │                                                        │
    │ Residuos     [Bloqueado]   │    ALFA DETECTADO  |  MUESTRAS  |  1920 x 1080         │
    │ FPS          [Original ▼]  │    [Abrir video restaurado]                            │
    │ Segundo      [4.50 sec]    │                                                        │
    │                            │                                                        │
    │ ┌────────────────────────┐ │                                                        │
    │ │ [Comparar máscara]     │ │                                                        │
    │ │ [Exportar WebM alfa]   │ │                                                        │
    │ └────────────────────────┘ │                                                        │
    ├────────────────────────────┴────────────────────────────────────────────────────────┤
    │ Procesando 42%  ·  12.4 cuadros/s  ·  ETA 00:36     [Logs]    [Cancelar]             │
    │ ██████████████████████████────────────────────────────────────────────────────────── │
    └─────────────────────────────────────────────────────────────────────────────────────┘

### Dirección visual

- Azul noche / petróleo, menta, gradientes suaves, jerarquía tipográfica limpia y tarjetas con márgenes generosos.
- Acciones ancladas fuera del scroll y un monitor central grande para trabajo real.
- Comparación, vista de alfa y zoom integrados, no solo un cuadro de texto.
- Estados CUDA y alfa solo cuando sean verificados, nunca decorativos.
- Qt6 nativo, sin Electron y sin descargas de skins ni fuentes.

## C. Pasos para validar v0.6 con un clip de Filmora

1. Conservar v0.5 como respaldo y extraer v0.6 en otra carpeta.
2. Importar un WebM con transparencia real VP8/VP9. Confirmar que Alpha Restoration NO llama al modelo isnet-anime.
3. Elegir «Filmora · recorte manual». Dejar «Conservar máscara alfa» activado, antihalos suave.
4. Generar comparación PNG; alternar «Antes/Después» y «Máscara alfa», revisar pelo y orejas al 200 y 400 %.
5. Exportar WebM pequeño, verificar pista de audio y transparencia con varios fondos en OBS.
6. Solo después probar correcciones que modifiquen máscara, sin usar vídeos importantes como único archivo.
7. Comprobar también Quitar fondo, Upscaling, Modelos y prueba RTX de la versión anterior.
