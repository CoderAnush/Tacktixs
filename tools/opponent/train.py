"""Train the opponent model on the arrays written by prepare.py.

Every setting is a command-line argument and is written to <out>/config.json together with the
seed, so a run can be repeated exactly (up to GPU non-determinism). Peak GPU memory and wall
time are recorded in <out>/metrics.json next to the held-out accuracy per rating band.

Usage
-----
    python train.py <data_dir> <out_dir> [--steps 40000] [--batch 2048] [--channels 128]
        [--blocks 8] [--lr 2e-3] [--max-train 60000000] [--seed 1] [--init model.pt]
        [--train-dir DIR] [--val-dir DIR] [--test-dir DIR]
"""
from __future__ import annotations

import argparse
import json
import math
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

import evaluate as ev
import model as mdl

TRAIN_KEYS = ("pieces", "castle", "ep", "my_elo", "opp_elo", "move")


def batches(data: dict, batch: int, seed: int, steps: int):
    """Shuffled batches, gathered on a background thread so the GPU is not left waiting."""
    n = len(data["move"])
    out: queue.Queue = queue.Queue(maxsize=8)

    def produce() -> None:
        rng = np.random.default_rng(seed)
        order = rng.permutation(n)
        cursor = 0
        for _ in range(steps):
            if cursor + batch > n:
                order, cursor = rng.permutation(n), 0
            idx = np.sort(order[cursor : cursor + batch])
            cursor += batch
            out.put({k: torch.from_numpy(data[k][idx]) for k in TRAIN_KEYS})
        out.put(None)

    threading.Thread(target=produce, daemon=True).start()
    while (item := out.get()) is not None:
        yield item


def learning_rate(step: int, steps: int, peak: float, warmup: int = 500) -> float:
    """Linear warm-up, then a cosine decay to 2% of the peak."""
    if step < warmup:
        return peak * (step + 1) / warmup
    progress = (step - warmup) / max(1, steps - warmup)
    return peak * (0.02 + 0.98 * 0.5 * (1 + math.cos(math.pi * progress)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("data_dir", type=Path, help="holds train/, val/ and test/ unless overridden below")
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--steps", type=int, default=40_000)
    ap.add_argument("--batch", type=int, default=2048)
    ap.add_argument("--channels", type=int, default=128)
    ap.add_argument("--blocks", type=int, default=8)
    ap.add_argument("--cond-dim", type=int, default=64)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--max-train", type=int, default=60_000_000)
    ap.add_argument("--max-eval", type=int, default=2_000_000)
    ap.add_argument("--eval-every", type=int, default=5_000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--init", type=Path, help="continue from the weights in this model.pt")
    ap.add_argument("--train-dir", type=Path, help="train on this folder instead of <data_dir>/train")
    ap.add_argument("--val-dir", type=Path, help="validate on this folder instead of <data_dir>/val")
    ap.add_argument("--test-dir", type=Path, help="test on this folder instead of <data_dir>/test")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "config.json").write_text(json.dumps(vars(args), indent=2, default=str))

    torch.manual_seed(args.seed)
    device = torch.device("cuda")
    started = time.time()
    train = ev.load_split(args.train_dir or args.data_dir / "train", args.max_train)
    val = ev.load_split(args.val_dir or args.data_dir / "val", args.max_eval, args.seed)
    probe = {k: v[np.random.default_rng(0).permutation(len(val["move"]))[:200_000]]
             for k, v in val.items()}  # a fixed random sample of val, for the periodic check
    print(f"train {len(train['move']):,} positions, val {len(val['move']):,} "
          f"(loaded in {time.time() - started:.0f}s)", flush=True)

    model = mdl.OpponentModel(args.channels, args.blocks, args.cond_dim).to(device)
    if args.init:
        # our own earlier checkpoint, which stored its config with Path objects
        model.load_state_dict(torch.load(args.init, map_location=device, weights_only=False)["model"])
    model = model.to(memory_format=torch.channels_last)
    print(f"{mdl.parameter_count(model):,} parameters", flush=True)
    optimiser = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    torch.cuda.reset_peak_memory_stats()

    def predict(*tensors):
        with torch.autocast("cuda", dtype=torch.bfloat16):
            return model(*tensors)

    log: list[dict] = []
    train_started = time.time()
    running = 0.0
    for step, batch in enumerate(batches(train, args.batch, args.seed, args.steps)):
        for group in optimiser.param_groups:
            group["lr"] = learning_rate(step, args.steps, args.lr)
        tensors = [batch[k].to(device, non_blocking=True) for k in TRAIN_KEYS[:5]]
        target = batch["move"].to(device).long()
        model.train()
        loss = F.cross_entropy(predict(*tensors).float(), target)
        optimiser.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimiser.step()
        running += loss.item() if step % 50 == 0 else 0.0
        if (step + 1) % args.eval_every == 0 or step + 1 == args.steps:
            model.eval()
            report = ev.evaluate(predict, probe, 4096, device)
            entry = {"step": step + 1, "loss": running / max(1, args.eval_every // 50),
                     "val_top1": report["overall"]["top1"],
                     "val_macro_1100_1900": report["macro_1100_1900"],
                     "seconds": round(time.time() - train_started)}
            log.append(entry)
            running = 0.0
            print(json.dumps(entry), flush=True)

    train_seconds = time.time() - train_started
    model.eval()
    report = ev.evaluate(predict, val, 4096, device)
    test = ev.load_split(args.test_dir or args.data_dir / "test", args.max_eval, args.seed)
    test_report = ev.evaluate(predict, test, 4096, device)
    metrics = {
        "parameters": mdl.parameter_count(model),
        "train_positions_available": int(len(train["move"])),
        "positions_seen": args.steps * args.batch,
        "train_seconds": round(train_seconds),
        "peak_gpu_memory_mb": round(torch.cuda.max_memory_allocated() / 2**20),
        "gpu": torch.cuda.get_device_name(0),
        "val": report,
        "test": test_report,
        "log": log,
    }
    (args.out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    torch.save({"model": model.state_dict(), "config": json.loads(json.dumps(vars(args), default=str))},
               args.out_dir / "model.pt")
    print(f"done: test top-1 {test_report['overall']['top1']:.4f}, macro 1100-1900 "
          f"{test_report['macro_1100_1900']:.4f} (val {report['overall']['top1']:.4f}), peak {metrics['peak_gpu_memory_mb']} MB, "
          f"{train_seconds:.0f}s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
