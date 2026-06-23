from __future__ import annotations

import argparse
from pathlib import Path

from part3_teacher_web_prototype.voice_pipeline import DEFAULT_TTS_MODEL, run_voice_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the teacher voice distillation pipeline with MiniMax.")
    parser.add_argument("--dataset", default=None, help="Preferred dataset id, for example dataset_004.")
    parser.add_argument("--model", default=DEFAULT_TTS_MODEL, help="MiniMax speech model name.")
    parser.add_argument("--reuse-voice-id", default=None, help="Reuse an existing MiniMax voice_id and skip recloning.")
    parser.add_argument("--force-reclone", action="store_true", help="Force a brand new voice clone instead of reusing the latest voice_id.")
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent
    run_dir = run_voice_pipeline(
        root_dir,
        preferred_dataset=args.dataset,
        model=args.model,
        reuse_voice_id=args.reuse_voice_id,
        force_reclone=args.force_reclone,
    )
    print(f"Voice pipeline run completed: {run_dir}")


if __name__ == "__main__":
    main()
