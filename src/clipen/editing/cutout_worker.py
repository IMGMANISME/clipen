"""Offline subprocess for the separately installed cutout model (SAM 2.1 tiny on ONNX Runtime)."""

import json
import sys
from collections import deque
from pathlib import Path

SIZE = 1024
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)


def kept(mask):
    """The model's mask without stray specks: the largest piece and any piece at least a tenth of its size."""
    import numpy as np

    height, width = mask.shape
    labels = np.zeros(mask.shape, dtype=np.int32)
    sizes = [0]
    for y, x in zip(*np.nonzero(mask)):
        if labels[y, x]:
            continue
        label = len(sizes)
        labels[y, x] = label
        queue, count = deque([(y, x)]), 0
        while queue:
            cy, cx = queue.popleft()
            count += 1
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not labels[ny, nx]:
                    labels[ny, nx] = label
                    queue.append((ny, nx))
        sizes.append(count)
    if len(sizes) == 1:
        return mask, 0
    largest = max(sizes[1:])
    chosen = [label for label, size in enumerate(sizes) if label and size >= largest / 10]
    return np.isin(labels, chosen), len(chosen)


def same_object(before, after):
    """Whether a frame's mask is still the object followed: it overlaps where the object just was and
    kept roughly its size. A sudden jump means it left the frame, was hidden or the model latched on to
    something else."""
    (box_a, area_a), (box_b, area_b) = before, after
    x0, y0 = max(box_a[0], box_b[0]), max(box_a[1], box_b[1])
    x1, y1 = min(box_a[2], box_b[2]), min(box_a[3], box_b[3])
    overlap = max(0, x1 - x0) * max(0, y1 - y0)
    size = lambda b: (b[2] - b[0]) * (b[3] - b[1])  # noqa: E731
    union = size(box_a) + size(box_b) - overlap
    return union > 0 and overlap / union >= 0.4 and 0.5 <= area_b / max(area_a, 1e-9) <= 2


def inside_points(mask):
    """Points spread over the object, as fractions of the mask: in each of a 3×3 grid over it that the
    object fills a fair part of, the object's pixel closest to the middle of what it covers there. One
    point alone tells the model the person but not the bags they carry."""
    import numpy as np

    ys, xs = np.nonzero(mask)
    top, left, bottom, right = ys.min(), xs.min(), ys.max() + 1, xs.max() + 1
    points = []
    for row in range(3):
        for column in range(3):
            y0, y1 = top + (bottom - top) * row // 3, top + (bottom - top) * (row + 1) // 3
            x0, x1 = left + (right - left) * column // 3, left + (right - left) * (column + 1) // 3
            cell = mask[y0:y1, x0:x1]
            if cell.size == 0 or cell.mean() < 0.15:
                continue
            cy, cx = np.nonzero(cell)
            nearest = int(((cy - cy.mean()) ** 2 + (cx - cx.mean()) ** 2).argmin())
            points.append(((x0 + cx[nearest] + 0.5) / mask.shape[1], (y0 + cy[nearest] + 0.5) / mask.shape[0]))
    return points


def follow_box(bbox, size):
    """The next frame's prompt: where the object was, widened a little so it can move. A wide box takes in
    the background and the model picks that instead."""
    x0, y0, x1, y1 = bbox
    width, height = size
    grow_x, grow_y = (x1 - x0) * 0.08, (y1 - y0) * 0.08
    return (
        max(0.0, (x0 - grow_x) / width),
        max(0.0, (y0 - grow_y) / height),
        min(1.0, (x1 + grow_x) / width),
        min(1.0, (y1 + grow_y) / height),
    )


def main():
    import numpy as np
    import onnxruntime
    from PIL import Image, ImageFilter

    request = json.loads(Path(sys.argv[1]).read_text())
    model = Path(request["model"])
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = int(request.get("threads", 2))
    encoder = onnxruntime.InferenceSession(str(model / "vision_encoder.onnx"), options)
    decoder = onnxruntime.InferenceSession(str(model / "prompt_encoder_mask_decoder.onnx"), options)
    # One picture, or a run of consecutive frames where each frame is prompted with where the object
    # was in the frame before, so the cutout follows it as it moves.
    pictures = request.get("pictures") or [request["picture"]]
    outputs = request.get("outputs") or [request["output"]]
    box, reports, last, previous, points = request["box"], [], None, None, []
    for source, output in zip(pictures, outputs):
        picture = Image.open(source).convert("RGB")
        width, height = picture.size
        if box is None:
            # Lost earlier: the rest of the frames show nothing rather than something else.
            Image.new("RGBA", (width, height)).save(output)
            reports.append({"score": 0.0, "bbox": None, "coverage": 0.0, "pieces": 0})
            continue
        pixels = np.asarray(picture.resize((SIZE, SIZE), Image.BILINEAR), dtype=np.float32) / 255
        pixels = ((pixels - MEAN) / STD).transpose(2, 0, 1)[None].astype(np.float32)
        embeddings = encoder.run(None, {"pixel_values": pixels})
        x0, y0, x1, y1 = box
        # After the first frame, points on the object where it just was tell the model which thing in
        # the box is meant.
        scores, masks, _ = decoder.run(
            None,
            {
                "input_points": np.array([[[[x * SIZE, y * SIZE] for x, y in points]]], np.float32).reshape(
                    1, 1, len(points), 2
                ),
                "input_labels": np.ones((1, 1, len(points)), np.int64),
                "input_boxes": np.array([[[x0 * SIZE, y0 * SIZE, x1 * SIZE, y1 * SIZE]]], np.float32),
                "image_embeddings.0": embeddings[0],
                "image_embeddings.1": embeddings[1],
                "image_embeddings.2": embeddings[2],
            },
        )
        if previous is None:
            best = int(scores[0, 0].argmax())
        else:
            # Of the model's candidates, the one most like the object a frame ago.
            overlaps = [
                (
                    np.logical_and(masks[0, 0, k] > 0, previous).sum()
                    / max(1, np.logical_or(masks[0, 0, k] > 0, previous).sum())
                )
                for k in range(masks.shape[2])
            ]
            best = int(np.argmax(overlaps))
        logits = masks[0, 0, best]
        piece, pieces = kept(logits > 0)
        # Soft edges from the model's own confidence, limited to the pieces kept.
        soft = Image.fromarray((1 / (1 + np.exp(-logits * 4)) * 255).astype(np.uint8)).resize(
            (width, height), Image.BILINEAR
        )
        region = Image.fromarray(piece.astype(np.uint8) * 255).resize((width, height), Image.NEAREST)
        alpha = Image.fromarray(np.minimum(np.asarray(soft), np.asarray(region.filter(ImageFilter.MaxFilter(5)))))
        bbox = alpha.point(lambda value: 255 if value > 127 else 0).getbbox()
        coverage = float((np.asarray(alpha) > 127).mean())
        if last is not None and not (bbox and same_object(last, (bbox, coverage))):
            box = None
            Image.new("RGBA", (width, height)).save(output)
            reports.append({"score": round(float(scores[0, 0, best]), 3), "bbox": None, "coverage": 0.0, "pieces": 0})
            continue
        picture.putalpha(alpha)
        picture.save(output, optimize=len(pictures) == 1)
        if bbox and "pictures" in request:
            box, last, previous = follow_box(bbox, (width, height)), (bbox, coverage), piece
            points = inside_points(piece)
        reports.append(
            {
                "score": round(float(scores[0, 0, best]), 3),
                "bbox": [
                    round(bbox[0] / width, 4),
                    round(bbox[1] / height, 4),
                    round(bbox[2] / width, 4),
                    round(bbox[3] / height, 4),
                ]
                if bbox
                else None,
                "coverage": round(coverage, 4),
                "pieces": pieces,
            }
        )
    Path(request["report"]).write_text(json.dumps(reports if "pictures" in request else reports[0]))


if __name__ == "__main__":
    main()
