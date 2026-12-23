"""Run one instrument from an isolated mayapy process."""
import argparse
from pathlib import Path

from common import environment, initialize, save


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tool", choices=("agent", "asset", "lod"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--arms", nargs="+", choices=("fixed", "ai", "human"))
    parser.add_argument("--human-input", type=Path)
    parser.add_argument("--replay-decisions", type=Path, help="Directory of prior LOD raw measurements")
    parser.add_argument("--cases", nargs="+", help="AssetChecker cases for a separate follow-up run")
    parser.add_argument("--saved-v02", type=Path, help="Original local AssetChecker Python check package")
    args = parser.parse_args()
    if args.repeats < 1 or args.out.exists():
        parser.error("Use a positive repetition count and a fresh output directory.")
    cmds = initialize()
    import maya.standalone

    try:
        save(args.out / "environment.json", environment(cmds))
        if args.tool == "agent":
            from agent_trials import run
            run(cmds, args.out, args.repeats, args.arms or ["fixed", "ai"])
        elif args.tool == "asset":
            from asset_trials import run, saved_v02
            if args.saved_v02:
                saved_v02(cmds, args.out, args.repeats, args.saved_v02)
            else:
                run(cmds, args.out, args.repeats, args.arms or ["fixed", "ai"], args.cases)
        else:
            from lod_trials import run
            run(cmds, args.out, args.human_input, args.replay_decisions)
    finally:
        maya.standalone.uninitialize()


if __name__ == "__main__":
    main()
