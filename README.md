# MeinKorpus

An offline desktop app for reading, annotating and writing from research papers. Your library, notes and the optional AI all stay on your computer.

![Read mode](docs/screenshot_read.png)

## What is different

- **Highlights with meaning.** Mark a passage as finding, method, concept, critique or relevant; every highlight keeps its page.
- **From highlights to text.** Collections gather all highlights on a topic as evidence, with claims (who supports, who contradicts), a comparison matrix and a synthesis you write with page-exact citations (`[@key, p. 5]`).
- **Local AI, optional.** Runs on your own GPU through Ollama: ask your papers and get answers with page citations, find a source in your library for a sentence you wrote, claim map, gap finder, key points, explain or translate a selected passage. Everything the model writes is marked ✨ until you have checked it.
- **Offline by design.** No account, no cloud, no telemetry.
- **English and German** interface and AI answers.

Also included: citation graph, PRISMA review workflow, notes with tables, BibTeX/RIS/Word export, citation picker for Word and LaTeX.

## Install (Windows)

1. Download the source zip from [Releases](../../releases) and unzip it.
2. Double-click `run.bat`.

The first start needs internet once: it installs Python (if missing), the Python packages and Ollama. Later starts are offline.

Tips:

- The AI features need a GPU with about 8 GB of memory. Switch them on in the AI tab (⚙); the models (about 6 GB) are downloaded then. Without a GPU the app works normally, just without ✨.
- Your library is stored in `%APPDATA%\MeinKorpus`, separate from the program folder, so updating the program does not touch your data.
- If the window does not open, start `run_debug.bat` to see the error.
- Linux / macOS: `./run.sh` (needs Python 3.10+).

## Documentation

[How to use](docs/HOWTO.md) · [All features](docs/FEATURES.md) · [Research grounding](docs/RESEARCH.md)

MIT licence.
