"""Offline subprocess for the separately installed cutout model (SAM 2.1 tiny on ONNX Runtime)."""

import json
import sys
from collections import deque
from pathlib import Path

SIZE = 1024
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)


def kept(mask, exclude=()):
    """The model's mask without stray specks or excluded pieces: the largest remaining piece and any piece
    at least a tenth of its size."""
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
    # Any disconnected piece that contains an explicit exclude point is dropped before picking the subject.
    dropped = {
        int(labels[min(height - 1, max(0, int(y * height))), min(width - 1, max(0, int(x * width)))])
        for x, y in exclude
    }
    remaining = [(label, size) for label, size in enumerate(sizes) if label and label not in dropped]
    if not remaining:
        return np.zeros_like(mask), 0
    largest = max(size for _, size in remaining)
    chosen = [label for label, size in remaining if size >= largest / 10]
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


def outside_points(mask, box):
    """Background points inside the next frame's box, buffered well away from the object's edge, so
    dark doors or shadows inside the box do not creep onto the subject as it moves."""
    import numpy as np
    from PIL import Image, ImageFilter

    height, width = mask.shape
    x0 = max(0, int(box[0] * width))
    y0 = max(0, int(box[1] * height))
    x1 = min(width, max(x0 + 1, int(box[2] * width)))
    y1 = min(height, max(y0 + 1, int(box[3] * height)))
    dilated = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(19))) > 0
    background = ~dilated
    points = []
    for row in range(3):
        for column in range(3):
            cy0, cy1 = y0 + (y1 - y0) * row // 3, y0 + (y1 - y0) * (row + 1) // 3
            cx0, cx1 = x0 + (x1 - x0) * column // 3, x0 + (x1 - x0) * (column + 1) // 3
            cell = background[cy0:cy1, cx0:cx1]
            if cell.size == 0 or cell.mean() < 0.55:
                continue
            ys, xs = np.nonzero(cell)
            nearest = int(((ys - ys.mean()) ** 2 + (xs - xs.mean()) ** 2).argmin())
            points.append(((cx0 + xs[nearest] + 0.5) / width, (cy0 + ys[nearest] + 0.5) / height))
    return points[:4]


def choose_first(scores, masks, include=(), exclude=()):
    """Of the model's candidate masks on the first frame, the one that best respects any include/exclude
    points (covering include points and avoiding exclude points), breaking ties by model confidence."""
    if not include and not exclude:
        return int(scores[0, 0].argmax())
    height, width = masks.shape[3], masks.shape[4]

    def rank(candidate):
        mask = masks[0, 0, candidate] > 0
        hits = sum(
            1
            for x, y in include
            if mask[min(height - 1, max(0, int(y * height))), min(width - 1, max(0, int(x * width)))]
        )
        avoids = sum(
            1
            for x, y in exclude
            if not mask[min(height - 1, max(0, int(y * height))), min(width - 1, max(0, int(x * width)))]
        )
        return (hits + avoids, float(scores[0, 0, candidate]))

    return max(range(masks.shape[2]), key=rank)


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


def filled(mask):
    """The mask with every hole it encloses filled: sunglasses, a dark bag strap or a shadow inside a person
    are part of them, and text showing through them reads as a flicker."""
    import numpy as np

    height, width = mask.shape
    outside = np.zeros(mask.shape, dtype=bool)
    queue = deque((y, x) for y in range(height) for x in (0, width - 1) if not mask[y, x])
    queue.extend((y, x) for x in range(width) for y in (0, height - 1) if not mask[y, x])
    for y, x in queue:
        outside[y, x] = True
    while queue:
        cy, cx = queue.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < height and 0 <= nx < width and not mask[ny, nx] and not outside[ny, nx]:
                outside[ny, nx] = True
                queue.append((ny, nx))
    # Only small holes: a large one is real background seen through, such as between an arm and the body.
    holes, result = ~mask & ~outside, mask.copy()
    seen = np.zeros(mask.shape, dtype=bool)
    for y, x in zip(*np.nonzero(holes)):
        if seen[y, x]:
            continue
        seen[y, x] = True
        queue, hole = deque([(y, x)]), [(y, x)]
        while queue:
            cy, cx = queue.popleft()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < height and 0 <= nx < width and holes[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    queue.append((ny, nx))
                    hole.append((ny, nx))
        if len(hole) <= mask.sum() * 0.08:
            for hy, hx in hole:
                result[hy, hx] = True
    return result


def box_mean(x, r):
    """Mean over a (2r+1)² window at every pixel, edges repeated."""
    import numpy as np

    size = 2 * r + 1
    c = np.cumsum(np.pad(x, ((r + 1, r), (r + 1, r)), mode="edge"), 0)
    c = c[size:] - c[:-size]
    c = np.cumsum(c, 1)
    return (c[:, size:] - c[:, :-size]) / (size * size)


def refined(probability, picture, kept_region):
    """A full-size alpha whose edge follows the picture's own edges (a guided filter), so hair, hands and
    bags keep their outline instead of the model's coarse 256-pixel blur; inside the outline it is solid."""
    import numpy as np
    from PIL import Image, ImageFilter

    width, height = picture.size
    guide = np.asarray(picture.convert("L"), np.float32) / 255
    rough = np.asarray(Image.fromarray((probability * 255).astype(np.uint8)).resize((width, height), Image.BILINEAR))
    rough = rough.astype(np.float32) / 255
    r, eps = max(4, width // 160), 1e-3
    mean_i, mean_p = box_mean(guide, r), box_mean(rough, r)
    a = (box_mean(guide * rough, r) - mean_i * mean_p) / (box_mean(guide * guide, r) - mean_i * mean_i + eps)
    b = mean_p - a * mean_i
    alpha = box_mean(a, r) * guide + box_mean(b, r)
    alpha = np.clip((alpha - 0.5) * 3 + 0.5, 0, 1)
    region = Image.fromarray(kept_region.astype(np.uint8) * 255).resize((width, height), Image.NEAREST)
    inside = np.asarray(region.filter(ImageFilter.MinFilter(9))) > 0
    region = np.asarray(region.filter(ImageFilter.MaxFilter(9))) > 0
    return Image.fromarray((np.maximum(alpha, inside) * region * 255).astype(np.uint8))


def save(picture, output, single):
    if str(output).endswith(".webp"):
        picture.save(output, "WEBP", quality=90, method=4)
    else:
        picture.save(output, optimize=single)


def main():
    import numpy as np
    import onnxruntime
    from PIL import Image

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
    follow = "pictures" in request
    box, last, previous = request["box"], None, None
    pos_points = [tuple(point) for point in (request.get("include") or ())]
    neg_points = [tuple(point) for point in (request.get("exclude") or ())]
    # First every frame is found; the edges are drawn once all are known, so each can be steadied by
    # the frames around it.
    found = []
    for source in pictures:
        picture = Image.open(source).convert("RGB")
        width, height = picture.size
        if box is None:
            # Lost earlier: the rest of the frames show nothing rather than something else.
            found.append(None)
            continue
        pixels = np.asarray(picture.resize((SIZE, SIZE), Image.BILINEAR), dtype=np.float32) / 255
        pixels = ((pixels - MEAN) / STD).transpose(2, 0, 1)[None].astype(np.float32)
        embeddings = encoder.run(None, {"pixel_values": pixels})
        x0, y0, x1, y1 = box
        # Frame 0 uses any caller-supplied include/exclude points; later frames use points on the object
        # and safely buffered background points inside the box.
        all_points = pos_points + neg_points
        labels = [1] * len(pos_points) + [0] * len(neg_points)
        scores, masks, _ = decoder.run(
            None,
            {
                "input_points": np.array([[[[x * SIZE, y * SIZE] for x, y in all_points]]], np.float32).reshape(
                    1, 1, len(all_points), 2
                ),
                "input_labels": np.array([[labels]], np.int64).reshape(1, 1, len(all_points)),
                "input_boxes": np.array([[[x0 * SIZE, y0 * SIZE, x1 * SIZE, y1 * SIZE]]], np.float32),
                "image_embeddings.0": embeddings[0],
                "image_embeddings.1": embeddings[1],
                "image_embeddings.2": embeddings[2],
            },
        )
        if previous is None:
            best = choose_first(scores, masks, pos_points, neg_points)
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
        piece, pieces = kept(logits > 0, exclude=neg_points if previous is None else ())
        score = round(float(scores[0, 0, best]), 3)
        rows, columns = np.nonzero(piece)
        bbox = (
            (
                columns.min() * width // piece.shape[1],
                rows.min() * height // piece.shape[0],
                (columns.max() + 1) * width // piece.shape[1],
                (rows.max() + 1) * height // piece.shape[0],
            )
            if len(rows)
            else None
        )
        coverage = float(piece.mean())
        if last is not None and not (bbox and same_object(last, (bbox, coverage))):
            box = None
            found.append({"score": score})
            continue
        piece = filled(piece)
        probability = np.where(piece, np.maximum(1 / (1 + np.exp(-logits)), 0.9), 1 / (1 + np.exp(-logits)))
        found.append({"probability": probability, "piece": piece, "score": score, "pieces": pieces})
        if bbox and follow:
            box, last, previous = follow_box(bbox, (width, height)), (bbox, coverage), piece
            pos_points = inside_points(piece)
            neg_points = outside_points(piece, box)
    reports = []
    for n, (source, output) in enumerate(zip(pictures, outputs)):
        picture = Image.open(source).convert("RGB")
        width, height = picture.size
        frame = found[n]
        if not frame or "probability" not in frame:
            Image.new("RGBA", (width, height)).save(output)
            reports.append({"score": (frame or {}).get("score", 0.0), "bbox": None, "coverage": 0.0, "pieces": 0})
            continue
        # A pixel the model flips on for one frame and off the next is what flickers; the middle value
        # of this frame and its neighbours keeps what holds and drops what does not.
        near = [
            found[k]["probability"]
            for k in (n - 1, n, n + 1)
            if 0 <= k < len(found) and found[k] and "probability" in found[k]
        ]
        steady = np.median(np.stack(near), 0) if len(near) == 3 else frame["probability"]
        region = np.logical_or.reduce(
            [found[k]["piece"] for k in (n - 1, n, n + 1) if 0 <= k < len(found) and found[k] and "piece" in found[k]]
        )
        alpha = refined(steady, picture, region & (steady > 0.3) | frame["piece"])
        bbox = alpha.point(lambda value: 255 if value > 127 else 0).getbbox()
        picture.putalpha(alpha)
        save(picture, output, not follow)
        reports.append(
            {
                "score": frame["score"],
                "bbox": [
                    round(bbox[0] / width, 4),
                    round(bbox[1] / height, 4),
                    round(bbox[2] / width, 4),
                    round(bbox[3] / height, 4),
                ]
                if bbox
                else None,
                "coverage": round(float((np.asarray(alpha) > 127).mean()), 4),
                "pieces": frame["pieces"],
            }
        )
    Path(request["report"]).write_text(json.dumps(reports if follow else reports[0]))


if __name__ == "__main__":
    main()
