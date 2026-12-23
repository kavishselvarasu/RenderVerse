# Phase 3 · Trusted training pilot

The Train tab runs a fixed PyTorch classifier on the scikit-learn digits dataset (UCI Optical Recognition of Handwritten Digits, Alpaydin and Kaynak). The worker accepts an epoch count from 1 through 20. It accepts no files, script paths, package names or dataset URLs. Keep the worker private. This is a functionality check for a GPU service. This small dataset can be faster on CPU.

## Windows NVIDIA worker

Start Docker Desktop in Linux container mode. From the repository root with your backend Python environment active, run the following. The one-time image build downloads several GB and needs internet access. The launcher still checks the two render images.

```powershell
docker build -t renderverse-train:1 ./ml
docker run --rm --network none --gpus all --entrypoint python renderverse-train:1 -c "import torch; print(torch.cuda.get_device_name(0))"
python launch.py
```

Open http://127.0.0.1:8000 and select **Train**. Use the configured worker key if required. Start five epochs and download the ZIP before switching tabs. It contains model.safetensors and metrics.json. Training jobs use the render queue, cancellation token, sandbox, timeout and optional GPU checks. Training downloads are temporary and do not enter saved render history. The device reading includes other processes. Peak allocated measures PyTorch tensor memory for this process.

Extract the ZIP to a new folder named digits-check under the project root. Verify the predictions in a separate CPU process with the same image.

```powershell
docker run --rm --network none --read-only --tmpfs /tmp -v "${PWD}/digits-check:/output:ro" renderverse-train:1 --verify
```

The worker shuffles 1,797 images using seed 42 and trains on 1,400. Validation uses the remaining 397 images after each epoch. The model has 64 inputs, 128 ReLU hidden units and 10 outputs. The ZIP includes CPU reference predictions from the trained weights. A fresh process checks all predictions before the worker releases the ZIP. Accuracy is a validation metric, not a generalization guarantee. Repeated CUDA runs may vary.

## CPU development check

In a separate Python 3.12 environment install PyTorch 2.8.0 CPU and the packages in ml/requirements.txt. Create an empty output folder and run the following.

```sh
python ml/train.py --device cpu --epochs 5 --output results
python ml/train.py --verify --output results
```

The API explicitly uses the CUDA default. Do not accept user code or silently fall back to CPU. Before closing the phase, verify the real CUDA download, temperature and memory readings, queued and active cancellation, and a render immediately after a cancelled training job.
