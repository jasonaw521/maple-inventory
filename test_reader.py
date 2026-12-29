"""
Test the tooltip reader on a labelled recording.

  py test_reader.py                 fair test: for each recording, learn from the
                                    others and read a small sample of it
  py test_reader.py --all           the same, reading every picture
  py test_reader.py --folder X      holdout within one recording: learn from odd
                                    hovers, read even hovers
  py test_reader.py --learn         learn letters from every labelled hover and
                                    save glyphs\\glyphs.json (+ .png to check by eye)
  py test_reader.py --saved         read with the saved glyphs (in-sample if they
                                    were learned from the same recording)
  py test_reader.py --folder recordings\\B --learn-from recordings\\A recordings\\C
                                    cross test: learn from A and C (from scratch),
                                    read B. Saves nothing.
  Any mode takes --folder recordings\\<name> (default: newest with labels.json).

A recording folder needs log.json (from hover_recorder.py) and labels.json
({"02": "Item Name", ...}; null for hovers that aren't items).
"""

import argparse
import json
from pathlib import Path

import tooltip_reader as tr

HERE = Path(__file__).resolve().parent
SAMPLE_SIZE = 8


def newest_labelled():
    folders = sorted(p.parent for p in (HERE / "recordings").glob("*/labels.json"))
    if not folders:
        raise SystemExit("No recording with labels.json found.")
    return folders[-1]


def load_frames(folder):
    """[(hover_number, file_name, rgb, cursor_in_picture, true_name), ...]"""
    log = json.loads((folder / "log.json").read_text(encoding="utf-8"))
    labels = json.loads((folder / "labels.json").read_text(encoding="utf-8"))
    frames = []
    for hover in log["hovers"]:
        number = hover["file"][6:8]
        if labels.get(number) is None:
            continue
        cursor = (hover["cursor"][0] - hover["crop"][0], hover["cursor"][1] - hover["crop"][1])
        rgb = tr.load_rgb(folder / hover["file"])
        frames.append((int(number), hover["file"], rgb, cursor, labels[number]))
    return frames


def bands_for(frames):
    """[(band, true_name)] for frames where the name line was found, plus misses."""
    samples, misses = [], []
    for number, name, rgb, cursor, truth in frames:
        dot = tr.find_dot(rgb, cursor)
        band = None if dot is None else tr.name_band(rgb, dot)
        if band is None:
            misses.append(name)
        else:
            samples.append((band, truth))
    return samples, misses


def score(frames, glyphs):
    """Read every frame; print results. Wrong readings are the serious failure."""
    right, unread, wrong = 0, [], []
    for number, name, rgb, cursor, truth in frames:
        got = tr.read_name(rgb, cursor, glyphs)
        if got == truth:
            right += 1
        elif got is None:
            unread.append((name, truth))
        else:
            wrong.append((name, truth, got))
    print(f"  read correctly: {right} of {len(frames)} pictures")
    print(f"  not read (rejected, no guess): {len(unread)}")
    for name, truth in unread:
        print(f"    {name}: {truth}")
    print(f"  WRONG names: {len(wrong)}")
    for name, truth, got in wrong:
        print(f"    {name}: expected {truth!r}, got {got!r}")
    return right, unread, wrong


def score_pairs(frames, glyphs):
    """Hover-level result: both pictures must agree (read_hover)."""
    by_hover = {}
    for frame in frames:
        by_hover.setdefault(frame[0], []).append(frame)
    accepted = correct = 0
    for number, pair in sorted(by_hover.items()):
        if len(pair) < 2:
            continue
        (_, _, rgb_a, cur_a, truth), (_, _, rgb_b, cur_b, _) = pair[:2]
        got = tr.read_hover(rgb_a, cur_a, rgb_b, cur_b, glyphs)
        accepted += got is not None
        correct += got == truth
    pairs = sum(len(p) >= 2 for p in by_hover.values())
    print(f"  hovers with both pictures: {pairs}; accepted: {accepted}; "
          f"accepted and correct: {correct}")


def pick_sample(frames, size):
    """A small fixed sample spread over the hovers (same every run)."""
    numbers = sorted({f[0] for f in frames})
    if len(numbers) <= size:
        return frames
    step = len(numbers) / size
    chosen = {numbers[int(i * step)] for i in range(size)}
    return [f for f in frames if f[0] in chosen]


def main():
    parser = argparse.ArgumentParser(description="Test the tooltip reader.")
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--all", action="store_true", help="test every hover, not a sample")
    parser.add_argument("--learn", action="store_true", help="learn from all and save glyphs")
    parser.add_argument("--saved", action="store_true", help="test with the saved glyphs")
    parser.add_argument("--learn-from", type=Path, nargs="+",
                        help="cross test: learn from these recordings, read --folder")
    args = parser.parse_args()
    if not (args.folder or args.learn or args.saved or args.learn_from):
        return leave_one_out(args.all)
    folder = args.folder or newest_labelled()
    frames = load_frames(folder)
    print(f"Recording: {folder.name}, {len(frames)} labelled pictures")

    if args.learn_from:
        train = [f for other in args.learn_from for f in load_frames(other)]
        samples, misses = bands_for(train)
        model, report = tr.learn_glyphs(samples)
        test = frames if args.all else pick_sample(frames, SAMPLE_SIZE)
        print(f"Cross test: learned from {len(train)} pictures in "
              f"{', '.join(p.name for p in args.learn_from)}; reading {len(test)} pictures")
        print_learning(model, report, misses)
        score(test, model)
        score_pairs(test, model)
        return

    if args.learn:
        model, report = tr.relearn_and_save()   # all recordings + names typed in the app
        folders = sorted(p.parent for p in (HERE / "recordings").glob("*/labels.json"))
        train = [f for other in folders for f in load_frames(other)]
        print(f"Learned from {len(folders)} recordings and typed names; saved to {tr.GLYPHS_FILE}")
        print_learning(model, report, [])
        score(train, model)
        return

    if args.saved:
        model = tr.load_glyphs()
        test = frames if args.all else pick_sample(frames, SAMPLE_SIZE)
        print(f"Saved model, {len(test)} pictures (in-sample if learned from this recording)")
        score(test, model)
        score_pairs(test, model)
        return

    train = [f for f in frames if f[0] % 2 == 1]
    test = [f for f in frames if f[0] % 2 == 0]
    if not args.all:
        test = pick_sample(test, SAMPLE_SIZE)
    samples, misses = bands_for(train)
    model, report = tr.learn_glyphs(samples)
    print(f"Holdout: learned from {len(train)} odd-hover pictures; "
          f"testing {len(test)} even-hover pictures")
    print_learning(model, report, misses)
    score(test, model)
    score_pairs(test, model)


def leave_one_out(everything=False):
    """Default test: for each labelled recording, learn from all the others and
    read a small sample of it (or all of it with --all)."""
    folders = sorted(p.parent for p in (HERE / "recordings").glob("*/labels.json"))
    frames = {f: load_frames(f) for f in folders}
    total_right = total_wrong = total = 0
    for folder in folders:
        train = [x for other in folders if other != folder for x in frames[other]]
        samples, _ = bands_for(train)
        model, _ = tr.learn_glyphs(samples)
        test = frames[folder] if everything else pick_sample(frames[folder], SAMPLE_SIZE)
        print(f"{folder.name}: learned from the other {len(folders) - 1} recordings, "
              f"reading {len(test)} pictures")
        right, unread, wrong = score(test, model)
        total_right += right
        total_wrong += len(wrong)
        total += len(test)
    print(f"\nAll recordings: {total_right} of {total} read correctly, {total_wrong} WRONG")


def print_learning(model, report, misses):
    print(f"  letters known ({len(model['letters'])}): {''.join(sorted(model['letters']))}")
    for line in report + [f"name line not found (training): {m}" for m in misses]:
        print("  " + line)


if __name__ == "__main__":
    main()
