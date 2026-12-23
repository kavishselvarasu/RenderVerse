"""Fixed scikit-learn digits experiment. No external data or user code."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import torch
from torch import nn
from safetensors.torch import save_file, load_file


def model():
    return nn.Sequential(nn.Linear(64, 128), nn.ReLU(), nn.Linear(128, 10))


def dataset():
    from sklearn.datasets import load_digits
    x, y = load_digits(return_X_y=True)
    order = torch.randperm(len(y), generator=torch.Generator().manual_seed(42))
    return torch.tensor(x, dtype=torch.float32)[order] / 16, torch.tensor(y, dtype=torch.long)[order]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, choices=range(1, 21), default=5)
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    parser.add_argument("--output", type=Path, default=Path("/output"))
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(2)
    torch.manual_seed(42)
    x, y = dataset()
    out = args.output
    weights = out / "model.safetensors"
    metrics = out / "metrics.json"
    net = model()
    if args.verify:
        net.load_state_dict(load_file(str(weights)))
        with torch.no_grad():
            predictions = net.eval()(x[1400:]).argmax(1).tolist()
        if predictions != json.loads(metrics.read_text())["predictions"]:
            raise RuntimeError("Reloaded predictions differ")
        print("Verified held-out predictions", flush=True)
        return

    device = args.device
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA required")
    net.to(device)
    x, y = x.to(device), y.to(device)
    optimizer = torch.optim.Adam(net.parameters(), lr=0.003)
    records = []
    for epoch in range(1, args.epochs + 1):
        net.train()
        for idx in torch.randperm(1400, device=device).split(64):
            optimizer.zero_grad()
            loss = nn.functional.cross_entropy(net(x[idx]), y[idx])
            loss.backward()
            optimizer.step()
        with torch.no_grad():
            logits = net.eval()(x[1400:])
            record = dict(epoch=epoch, loss=nn.functional.cross_entropy(logits, y[1400:]).item(),
                          accuracy=(logits.argmax(1) == y[1400:]).float().mean().item(),
                          vram_mib=torch.cuda.max_memory_allocated() / 2**20 if device == "cuda" else None)
        records.append(record)
        print("RV_EPOCH " + json.dumps(record, allow_nan=False), flush=True)

    net.cpu()
    save_file(net.state_dict(), str(weights))
    with torch.no_grad():
        predictions = net(x[1400:].cpu()).argmax(1).tolist()
    metrics.write_text(json.dumps(dict(dataset="sklearn digits", seed=42, train_size=1400,
        validation_size=len(predictions), device=device, torch=torch.__version__, batch=64, lr=0.003,
        epochs=records, predictions=predictions), indent=2))
    subprocess.run([sys.executable, __file__, "--verify", "--output", str(out)], check=True)
    with ZipFile(out / "training.zip", "w") as bundle:
        for file in (weights, metrics):
            bundle.write(file, file.name)


if __name__ == "__main__":
    main()
