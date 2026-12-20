"""Evaluate BiRefNet's large deformable-convolution samples in smaller chunks."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory


def _tile_interpolation(node, named, producers, uses):
    from onnx import TensorProto, helper, numpy_helper

    prefix = node.name.removesuffix("Mul_9")
    shape_input = named[prefix + "Reshape_8"].input[1]
    batch, groups, channels, kernel, height, width = numpy_helper.to_array(
        producers[shape_input].attribute[0].t
    ).tolist()
    queries = kernel * height * width
    bytes_per_query = batch * groups * channels * 4
    full_size = queries * bytes_per_query
    if full_size < 128 * 1024**2:
        return [], []

    gathers = [named[prefix + suffix] for suffix in ("GatherND", "GatherND_1", "GatherND_2", "GatherND_3")]
    transposes = [named[prefix + f"Transpose_{2*i+1}"] for i in range(4)]
    features = [named[prefix + f"Reshape_{8+3*i}"] for i in range(4)]
    weights = [named[prefix + f"Reshape_{i+1}"].output[0] for i in range(4)]
    products = [named[prefix + f"Mul_{i+5}"] for i in range(4)]
    summed = named[prefix + "Sum"]
    modulation = named[prefix + "Reshape_18"].output[0]
    replaced = [*gathers, *transposes, *features, *products, summed]
    for gather, transpose, feature, weight, product in zip(gathers, transposes, features, weights, products):
        if (gather.op_type != "GatherND" or gather.attribute[0].i != 2
                or list(transpose.attribute[0].ints) != [0, 1, 3, 2]
                or list(transpose.input) != list(gather.output)
                or feature.input[0] != transpose.output[0]
                or list(product.input) != [weight, feature.output[0]]):
            raise ValueError("La interpolación BiRefNet no tiene la estructura esperada.")
    if (list(summed.input) != [p.output[0] for p in products]
            or list(node.input) != [summed.output[0], modulation]
            or any(uses[old.output[0]] != 1 for old in replaced)):
        raise ValueError("La interpolación BiRefNet comparte salidas inesperadas.")

    generated = []

    def emit(op, suffix, inputs, **attributes):
        name = prefix + "Tiled_" + suffix
        output = name + "_out"
        generated.append(helper.make_node(op, inputs, [output], name=name, **attributes))
        return output

    def constant(suffix, values):
        tensor = helper.make_tensor("", TensorProto.INT64, [len(values)], values)
        return emit("Constant", suffix, [], value=tensor)

    # GatherND already returns [batch, group, query, channel]. Multiply in that
    # layout so each block avoids materializing a full channel-first tensor.
    weight_shape = constant("weight_shape", [batch, groups, queries, 1])
    weights = [emit("Reshape", f"weight_{i}", [weight, weight_shape])
               for i, weight in enumerate([*weights, modulation])]
    query_axis = constant("query_axis", [2])
    tile_count = (full_size + 96*1024**2 - 1) // (96*1024**2)
    tile_size = (queries + tile_count - 1) // tile_count
    tiles = []
    for tile, start in enumerate(range(0, queries, tile_size)):
        lo = constant(f"lo_{tile}", [start])
        hi = constant(f"hi_{tile}", [min(start + tile_size, queries)])
        weighted = []
        for i, gather in enumerate(gathers):
            coords = emit("Slice", f"coords_{i}_{tile}", [gather.input[1], lo, hi, query_axis])
            values = emit("GatherND", f"gather_{i}_{tile}", [gather.input[0], coords], batch_dims=2)
            factor = emit("Slice", f"factor_{i}_{tile}", [weights[i], lo, hi, query_axis])
            weighted.append(emit("Mul", f"weighted_{i}_{tile}", [factor, values]))
        # Preserve the same four-input Sum and the order of its inputs.
        summed_tile = emit("Sum", f"sum_{tile}", weighted)
        factor = emit("Slice", f"modulation_{tile}", [weights[4], lo, hi, query_axis])
        tiles.append(emit("Mul", f"modulated_{tile}", [summed_tile, factor]))
    joined = emit("Concat", "merge", tiles, axis=2)
    ordered = emit("Transpose", "channel_first", [joined], perm=[0, 1, 3, 2])
    generated.append(helper.make_node("Reshape", [ordered, shape_input], list(node.output),
                                      name=prefix + "Tiled_final"))
    return replaced, generated


def _write_tiled_model(original: Path, output: Path):
    import onnx

    model = onnx.load(original, load_external_data=False)
    nodes = list(model.graph.node)
    named = {node.name: node for node in nodes}
    producers = {value: node for node in nodes for value in node.output}
    uses = Counter(value for node in nodes for value in node.input)
    removed = set()
    replacements = {}
    for node in nodes:
        if node.op_type == "Mul" and node.name.endswith("/atrous_conv/Mul_9"):
            deleted, added = _tile_interpolation(node, named, producers, uses)
            if added:
                removed.update(old.name for old in deleted)
                replacements[node.name] = added
    if not replacements:
        raise ValueError("El modelo BiRefNet no contiene las interpolaciones esperadas.")

    model.graph.ClearField("node")
    for node in nodes:
        if node.name not in removed:
            model.graph.node.extend(replacements.get(node.name, [node]))
    onnx.save(model, output)


def create_tiled_session(original: Path, providers):
    """Keep the verified model intact and use rembg's original mask processing."""
    import os
    import onnxruntime as ort
    from rembg.sessions.birefnet_general import BiRefNetSessionGeneral

    with TemporaryDirectory(prefix="mr-kimbo-birefnet-") as folder:
        optimized = Path(folder) / original.name
        _write_tiled_model(original, optimized)

        class LocalBiRefNet(BiRefNetSessionGeneral):
            @classmethod
            def download_models(cls, *args, **kwargs):
                return optimized

        options = ort.SessionOptions()
        if "OMP_NUM_THREADS" in os.environ:
            options.inter_op_num_threads = options.intra_op_num_threads = int(os.environ["OMP_NUM_THREADS"])
        return LocalBiRefNet("birefnet-general", options, providers=providers)
