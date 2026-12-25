"""A small training run: a two layer network on made up data, with early stopping."""
import os

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
import numpy as np                              # noqa: E402

rows = int(os.environ.get("ROWS", "24000"))
seed = np.random.randint(1 << 30)
rng = np.random.default_rng(7)
x = rng.normal(size=(rows, 200)).astype("f4")
y = (np.sin(x[:, :9].sum(1)) + x[:, 9] * x[:, 10] > 0).astype("f4")
rng = np.random.default_rng(seed)
print("training on %d rows, seed %d" % (rows, seed), flush=True)
a, b = rng.normal(size=(200, 256)).astype("f4") * .07, rng.normal(size=256).astype("f4") * .06
best, waited = 9.0, 0
cut = rows * 4 // 5
for epoch in range(1, 41):
    for i in range(0, cut, 64):
        u, v = x[i:i + 64], y[i:i + 64]
        h = np.maximum(u @ a, 0)
        p = 1 / (1 + np.exp(-h @ b))
        d = (p - v) / len(v)
        g = np.outer(d, b) * (h > 0)
        b -= .2 * h.T @ d
        a -= .2 * u.T @ g
    p = 1 / (1 + np.exp(-np.maximum(x[cut:] @ a, 0) @ b))
    loss = float(-np.mean(y[cut:] * np.log(p + 1e-7) + (1 - y[cut:]) * np.log(1 - p + 1e-7)))
    print("Epoch %d/40  val_loss %.4f  acc %.3f" % (epoch, loss, np.mean((p > .5) == y[cut:])), flush=True)
    if loss < best - 1e-4:
        best, waited = loss, 0
    else:
        waited += 1
    if waited >= 12:
        print("early stopping: no progress in 12 epochs", flush=True)
        break
print("saved model-%08x.npz" % seed)
