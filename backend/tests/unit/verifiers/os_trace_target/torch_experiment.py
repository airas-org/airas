"""見られる側（torch）。テンソルとモデルを渡す関数を呼び、見張り役が読むはずの値を、プロセスの中で計算して expected.json に書く。"""

import hashlib
import json
from pathlib import Path

import numpy
import torch


def make_model():
    torch.manual_seed(0)
    return torch.nn.Sequential(
        torch.nn.Linear(4, 3), torch.nn.ReLU(), torch.nn.Linear(3, 2)
    )


def double(values, matrix, view):
    return values * 2


def same(array, tensor):
    return None


def predict(model, inputs):
    model.eval()
    with torch.no_grad():
        return model(inputs).argmax(dim=1)


def digest(tensor):
    return hashlib.sha256(tensor.contiguous().numpy().tobytes()).hexdigest()


def rows(tensor):
    return [hashlib.sha256(row.numpy().tobytes()).hexdigest() for row in tensor]


def weights(module, prefix=""):
    own = [
        [
            prefix + name,
            list(item.shape),
            str(item.dtype).removeprefix("torch."),
            digest(item.detach()),
        ]
        for kind in (module._parameters, module._buffers)
        for name, item in kind.items()
        if item is not None
    ]
    return own + [
        entry
        for name, child in module._modules.items()
        for entry in weights(child, f"{prefix}{name}.")
    ]


def layers(module):
    if not module._modules:
        return [
            {
                "kind": type(module).__name__,
                "size": [
                    value
                    for name, value in vars(module).items()
                    if not name.startswith("_") and type(value) is int and value >= 0
                ],
            }
        ]
    return [layer for child in module._modules.values() for layer in layers(child)]


def main():
    model = make_model()
    values, matrix = (
        torch.tensor([1, 2, 3]),
        torch.arange(12, dtype=torch.float32).reshape(4, 3),
    )
    doubled = double(values, matrix, matrix.t())
    array = numpy.arange(6, dtype=numpy.float32).reshape(2, 3)
    same(array, torch.from_numpy(array))
    predict(model, torch.ones(5, 4))
    expected = {
        "values": [digest(values), rows(values)],
        "matrix": [digest(matrix), rows(matrix)],
        "doubled": digest(doubled),
        "model": [
            hashlib.sha256(
                json.dumps(weights(model), separators=(",", ":")).encode()
            ).hexdigest(),
            layers(model),
        ],
    }
    Path("expected.json").write_text(json.dumps(expected))


if __name__ == "__main__":
    main()
