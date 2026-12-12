"""Convierte los pesos oficiales de YAMNet (Apache 2.0, Google) a ONNX.

Uso:  python scripts/build_yamnet_onnx.py yamnet.h5 salida.onnx

Los pesos se descargan de https://storage.googleapis.com/audioset/yamnet.h5 y la
arquitectura se reproduce de tensorflow/models (research/audioset/yamnet/yamnet.py).
La normalización por lotes (BN) se integra en los pesos de cada convolución.

Entrada del modelo:  "patches"  float32 [N, 96, 64]  (log-mel, 0,96 s por parche)
Salidas:             "scores"   float32 [N, 521]     (sigmoide, clases AudioSet)
                     "embeddings" float32 [N, 1024]
"""
import sys

import h5py
import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

EPS = 1e-4
LAYERS = [  # (tipo, stride, filtros)
    ("conv", 2, 32), ("sep", 1, 64), ("sep", 2, 128), ("sep", 1, 128),
    ("sep", 2, 256), ("sep", 1, 256), ("sep", 2, 512), ("sep", 1, 512),
    ("sep", 1, 512), ("sep", 1, 512), ("sep", 1, 512), ("sep", 1, 512),
    ("sep", 2, 1024), ("sep", 1, 1024),
]


def same_pads(size, k, s):
    out = -(-size // s)
    total = max((out - 1) * s + k - size, 0)
    return total // 2, total - total // 2, out


def main(h5_path, out_path):
    f = h5py.File(h5_path, "r")

    def get(layer, leaf):
        grp = f[layer][layer]
        return np.array(grp[leaf][...], dtype=np.float32)

    nodes, inits = [], []
    x = "x4"
    nodes.append(helper.make_node("Unsqueeze", ["patches", "axes1"], [x]))
    inits.append(numpy_helper.from_array(np.array([1], dtype=np.int64), "axes1"))
    h, wd = 96, 64

    def conv_bn_relu(inp, kernel_onnx, layer_bn, stride, k, group, tag):
        nonlocal h, wd
        mean = get(layer_bn, "moving_mean:0")
        var = get(layer_bn, "moving_variance:0")
        beta = get(layer_bn, "beta:0")
        inv = 1.0 / np.sqrt(var + EPS)
        wk = kernel_onnx * inv[:, None, None, None]
        b = beta - mean * inv
        if k == 3:
            pt, pb, oh = same_pads(h, 3, stride)
            pl, pr, ow = same_pads(wd, 3, stride)
        else:
            pt = pb = pl = pr = 0
            oh, ow = h, wd
        inits.append(numpy_helper.from_array(wk.astype(np.float32), f"{tag}_W"))
        inits.append(numpy_helper.from_array(b.astype(np.float32), f"{tag}_B"))
        nodes.append(helper.make_node(
            "Conv", [inp, f"{tag}_W", f"{tag}_B"], [f"{tag}_c"],
            kernel_shape=[k, k], strides=[stride, stride],
            pads=[pt, pl, pb, pr], group=group))
        nodes.append(helper.make_node("Relu", [f"{tag}_c"], [f"{tag}_r"]))
        h, wd = oh, ow
        return f"{tag}_r"

    for i, (kind, stride, filters) in enumerate(LAYERS, start=1):
        name = f"layer{i}"
        if kind == "conv":
            k = get(f"{name}/conv", "kernel:0")  # (3,3,1,32)
            x = conv_bn_relu(x, k.transpose(3, 2, 0, 1), f"{name}/conv/bn", stride, 3, 1, f"{name}_conv")
        else:
            dk = get(f"{name}/depthwise_conv", "depthwise_kernel:0")  # (3,3,C,1)
            c = dk.shape[2]
            x = conv_bn_relu(x, dk.transpose(2, 3, 0, 1), f"{name}/depthwise_conv/bn", stride, 3, c, f"{name}_dw")
            pk = get(f"{name}/pointwise_conv", "kernel:0")  # (1,1,C,F)
            x = conv_bn_relu(x, pk.transpose(3, 2, 0, 1), f"{name}/pointwise_conv/bn", 1, 1, 1, f"{name}_pw")

    nodes.append(helper.make_node("GlobalAveragePool", [x], ["gap"]))
    nodes.append(helper.make_node("Flatten", ["gap"], ["embeddings"], axis=1))
    kern = get("logits", "kernel:0")
    bias = get("logits", "bias:0")
    inits.append(numpy_helper.from_array(kern, "logits_W"))
    inits.append(numpy_helper.from_array(bias, "logits_B"))
    nodes.append(helper.make_node("Gemm", ["embeddings", "logits_W", "logits_B"], ["logits"]))
    nodes.append(helper.make_node("Sigmoid", ["logits"], ["scores"]))

    graph = helper.make_graph(
        nodes, "yamnet",
        [helper.make_tensor_value_info("patches", TensorProto.FLOAT, ["N", 96, 64])],
        [helper.make_tensor_value_info("scores", TensorProto.FLOAT, ["N", 521]),
         helper.make_tensor_value_info("embeddings", TensorProto.FLOAT, ["N", 1024])],
        inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)],
                              producer_name="analizador-makina")
    model.ir_version = 8
    model.doc_string = "YAMNet (Apache 2.0, Google). Convertido desde yamnet.h5."
    onnx.checker.check_model(model)
    onnx.save(model, out_path)
    print("OK", out_path)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
