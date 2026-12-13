"""STEP 2: chunk + embed + store in Qdrant. INCREMENTAL: unchanged documents are skipped.
    python build_index.py            (only new / changed documents are processed)
    python build_index.py --force    (wipe and rebuild everything, ~15 min)
Close the Streamlit app first: embedded Qdrant allows only one process at a time."""
import sys

from pipeline.rag import build_index, index_size

if __name__ == "__main__":
    rep = build_index(force="--force" in sys.argv)
    for k, v in rep.items():
        print(f"{k:8}: {len(v)} {v}")
    print(f"Collection size: {index_size()} chunks")
