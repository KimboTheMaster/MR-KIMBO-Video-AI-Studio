# MR. KIMBO Video AI Studio

Local, GPU-accelerated video processing for content creators, streamers and OBS Studio users. It focuses on background removal, alpha matting, preview and editing, and transparent WebM export for overlays and alerts.

**Current source snapshot: 0.7.9 development version.** This is source code, not a validated portable release.

## Features

- Local background removal with selectable segmentation models and a CUDA/CPU backend.
- Qt6 desktop interface, timeline trimming, preview and alpha-mask review.
- Quality profiles, precision matting experiments and WebM transparency checks.
- Optional video upscaling using a separately obtained Real-ESRGAN engine.
- Local processing: video files are not uploaded to a cloud service by the application; optional model and dependency downloads require internet access.

## Development setup

From the repository root, use Python 3.12 and a virtual environment:

```powershell
cd tools/bg-remover
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-qt.txt
.\.venv\Scripts\python.exe studio_qt.py
```

For an RTX/CUDA environment, use `requirements-gpu.txt` instead of `requirements.txt`, together with `requirements-qt.txt`; install compatible drivers and runtime dependencies. Use the model manager to obtain optional models. Model weights and external upscaling binaries are not included in this source repository.

Run the regression suite from `tools/bg-remover`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Documentation

- [Original background remover guide (Spanish / historical)](tools/bg-remover/README.md)
- [Upscaling guide](tools/bg-remover/UPSCALING.md)
- [Version 0.7.6 notes (Spanish)](docs/VIDEO_AI_STUDIO_V076.md)
- [Source migration and release status](MIGRATION.md)

## License

The project's original software is available under the MIT license. Third-party dependencies and models retain their own licenses; MR. KIMBO names and branding assets are not granted under the source-code license.

Contributions and reproducible bug reports are welcome. No new executable is provided until the independent build and tests are verified.
