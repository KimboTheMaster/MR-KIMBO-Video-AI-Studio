# MR. KIMBO Video AI Studio v0.7.4 — Timeline & Quality Edition

Status: implementation specification (not a compiled release).
Base: feature/video-ai-studio-v0.7.3-precision. Do not modify or overwrite v0.7.3 portable/release.

## Delivery stages
1. Inventory actual Qt6 editor modules, current timeline, preview, worker, export and test structure.
2. Implement non-destructive clip trim model: source_path, in_ms, out_ms, duration_ms, fps numerator/denominator; validate 0 <= in < out <= source duration; no source overwrite.
3. Timeline widget: thumbnails asynchronously cached by clip+timestamp+size, zoom anchored to cursor, horizontal scroll, draggable in/out handles, scrub/playhead, SMPTE-like time display and keyboard shortcuts. Cancel obsolete thumbnails on rapid zoom.
4. Preview: seek debounce, frame accuracy to codec capabilities, play/pause and loop selection, sync waveform/audio if available. Avoid blocking Qt GUI thread.
5. Export: honor in/out, handle video/audio timestamp reset, preserve alpha when codec supports it, explicit codec compatibility messages, cancellation and temp-file cleanup.
6. AI quality: add optional edge refinement and temporal stability settings with conservative defaults, and preserve original matte/preview; compare A/B on same frame/ROI, include model name and settings in result metadata.
7. UI polish: accessible controls, tooltips, keyboard focus, clear processing status, GPU memory visibility without expensive polling.
8. Portable Windows: Qt6 plugins, CUDA/cuDNN, Real-ESRGAN assets, model comparison and required runtime DLLs, split 7z archives and SHA256 manifest.

## Acceptance tests
- Empty/short/variable-frame-rate clips; trim at start/end; out-of-bounds drag; zoom while scrubbing; repeat import; cancellation.
- Audio/video sync after trim and transitions; transparency export; correct first/last frames within codec limitations.
- Baseline comparison v0.7.3 vs v0.7.4 for hair, fine edges, moving foreground, semitransparent material.
- GPU memory bounded and CPU fallback; no freezes when extracting thumbnails; no GUI thread model inference.
- Clean Windows launch, model availability, hashes, all 7z parts nonempty and complete; automated workflow success before release announcement.

## Release gate
Never call v0.7.4 downloadable until CI succeeds for release commit, complete portable assets and checksums are published, and extraction instructions are verified.
