# Independent repository

Source snapshot migrated from the original combined private project at commit `f0fc92c26ba7524ce773e1ad73c456007f7f469b`, branch `feature/video-ai-studio-v0.7.4-timeline-quality`. Although the historical branch name says 0.7.4, `studio_qt.py` declares `STUDIO_VERSION = "0.7.9"`. The original branch and older versions remain preserved in the private archive; no historical commits were rewritten or replicated here.

The source, assets, requirements, regression tests and relevant studio documentation were extracted without republishing old executables or model archives. The quality-gate workflow has been adapted to the independent `main` branch. Historical 0.7.4 Windows packaging and audit workflows are in `docs/legacy-ci/` for reference, not automatically run, because their branch and version-specific publishing assumptions need review before a 0.7.9 release. A green CI run and hardware/OBS verification are still required.
