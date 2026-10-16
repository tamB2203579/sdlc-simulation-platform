"""Manual smoke-test for the ingestion pipeline (TS-05 + TS-06).

Usage (from the backend/ directory):
    uv run python scripts/try_ingest.py <path-to-file> [--size 500] [--overlap 50]

Parses a .pdf/.docx/.md/.txt file, cleans it, splits it into chunks, and prints
a summary plus the first few chunks. Handy for eyeballing real documents.
"""

import argparse
import os
import sys

# Allow running as a plain script: put backend/ (this file's parent's parent) on the path.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.document_parser.errors import DocumentParserError  # noqa: E402
from app.services.ingestion_pipeline import ingest_file  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Try the ingestion pipeline on a file.")
    parser.add_argument("path", help="Path to a .pdf / .docx / .md / .txt file")
    parser.add_argument("--size", type=int, default=None, help="Chunk size (chars)")
    parser.add_argument("--overlap", type=int, default=None, help="Chunk overlap (chars)")
    parser.add_argument("--show", type=int, default=3, help="How many chunks to print")
    args = parser.parse_args()

    try:
        result = ingest_file(args.path, chunk_size=args.size, chunk_overlap=args.overlap)
    except DocumentParserError as exc:
        print(f"[ERROR] {type(exc).__name__}: {exc}")
        return 1

    print("=" * 70)
    print(f"File type   : {result.file_type}")
    print(f"Page count  : {result.page_count}")
    print(f"Clean chars : {len(result.cleaned_text)}")
    print(f"Chunks      : {result.chunk_count}")
    print("=" * 70)

    for chunk in result.chunks[: args.show]:
        preview = chunk.text[:300].replace("\n", " ")
        print(f"\n--- chunk {chunk.index} ({chunk.char_count} chars) ---")
        print(preview + ("..." if chunk.char_count > 300 else ""))

    if result.chunk_count > args.show:
        print(f"\n... and {result.chunk_count - args.show} more chunk(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
