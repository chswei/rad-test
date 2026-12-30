# AGENTS.md

This file provides guidance to AI coding agents (Claude Code, Codex, etc.) when working with code in this repository.

## Project Overview

This is a radiology examination PDF to Anki flashcard converter. The main script `create_anki_deck.py` processes PDF files containing Q&A pairs and converts them into Anki deck files (.apkg) with image-based flashcards.

## Development Commands

- **Run the main script**: `uv run create_anki_deck.py`
- **Install/sync dependencies**: `uv sync`
- **Run tests**: `uv run pytest`
- **Add runtime dependencies**: `uv add <package>`
- **Add development dependencies**: `uv add --dev <package>`
- **Important PDF dependency note**: use `PyMuPDF` / `pymupdf`; do not install the unrelated PyPI package named `fitz`.

## Architecture

- **Single script architecture**: `create_anki_deck.py` handles the entire conversion pipeline
- **Dependency management**: `pyproject.toml` and `uv.lock` define the reproducible uv environment
- **Tests**: `tests/` contains pytest coverage for stable Anki IDs and processing result checks
- **Input**: PDF files placed in `input/` directory
- **Output**: Anki deck files (.apkg) generated in `output/` directory
- **Processing flow**: PDF parsing → marker detection → image extraction → Anki deck creation

## Key Components

- **Marker detection**: Each page belongs to one main marker: the largest "Q1"/"A1"-style token in the top-left area, falling back to the special answer format "編號:xx". Unmarked pages, non-contiguous pages and competing markers are reported as warnings
- **Image extraction**: Renders whole pages (DPI set by `IMAGE_DPI`) and merges multi-page questions/answers
- **Anki generation**: Creates image-to-image flashcards using genanki library; card backs show both question and answer images
- **Stable Anki identity**: Deck/model IDs and note GUIDs are deterministic so reruns import consistently. All decks share one fixed note type; do not change `ANKI_MODEL_ID`, its name, fields or templates

## Configuration

Configuration constants (expected card count, input/output directories, image DPI) are defined at the top of `create_anki_deck.py`. Check the code for current values rather than relying on this file.
