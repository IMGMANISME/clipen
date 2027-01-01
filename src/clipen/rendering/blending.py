"""How a graphic meets the film beneath it, besides lying on top: as ink on it, as light on it, as paint that takes
the light and texture of what it is on, or as a place where the film goes soft.

One still is worked out here with NumPy for the pictures the AI and the person look at while designing; the film
itself uses the FFmpeg filters below, which give the same picture.
"""

from __future__ import annotations

# Each blend's colour that leaves the film as it is: what the page does not draw changes nothing.
GROUND = {"multiply": "white", "screen": "black", "overlay": "0x808080", "soft_light": "0x808080"}
_FFMPEG = {"multiply": "multiply", "screen": "screen", "overlay": "overlay", "soft_light": "softlight"}
BLENDS = (*GROUND, "paint", "blur")
# How much brighter than its surroundings a stone, a grain of wood or a patch of sun makes paint on it.
_BRIGHTEST = 1.25


def blend_of(profile) -> str:
    return profile.get("blend") if profile.get("blend") in BLENDS else "normal"


def filters(film, layer, k, blend, width, height, rate, clock, offset, during) -> list[str]:
    """FFmpeg filters that lay [layer] over [film] with the blend, ending in [film<k>]."""
    dx, dy = offset
    size = f"{width}x{height}"
    place = f"overlay={dx}:{dy}:eof_action=repeat"
    if blend == "normal":
        return [f"[{film}][{layer}]{place}:format=auto:{during}[film{k}]"]
    if blend in GROUND:
        return [
            f"color=c={GROUND[blend]}:s={size}:r={rate},{clock},format=gbrp[ground{k}]",
            f"[ground{k}][{layer}]{place}:format=gbrp:{during}[flat{k}]",
            f"[{film}]format=gbrp[under{k}]",
            f"[under{k}][flat{k}]blend=all_mode={_FFMPEG[blend]}:shortest=1,format=yuv420p[film{k}]",
        ]
    whole = [
        f"color=c=black:s={size}:r={rate},{clock},format=rgba,colorchannelmixer=aa=0[clear{k}]",
        f"[clear{k}][{layer}]{place}:format=rgb:{during}[page{k}]",
    ]
    if blend == "blur":
        # What the page draws is where, and how strongly, the film goes soft.
        return [
            *whole,
            f"[page{k}]alphaextract,format=gbrp[where{k}]",
            f"[{film}]format=gbrp,split=2[sharp{k}][soft{k}]",
            f"[soft{k}]gblur=sigma={height / 60:.2f}[softened{k}]",
            f"[sharp{k}][softened{k}][where{k}]maskedmerge,format=yuv420p[film{k}]",
        ]
    # Paint: the film's light at each place against the light around it, on the paint's own colour.
    return [
        *whole,
        f"[page{k}]split=2[colour{k}][shape{k}]",
        f"[shape{k}]alphaextract,format=gbrp[where{k}]",
        f"[{film}]format=gbrp,split=2[under{k}][lit{k}]",
        f"[lit{k}]format=gray,format=gbrp,split=2[here{k}][about{k}]",
        f"[about{k}]gblur=sigma={height / 20:.2f}[around{k}]",
        f"[here{k}]lutrgb=r=val/{_BRIGHTEST}:g=val/{_BRIGHTEST}:b=val/{_BRIGHTEST}[eased{k}]",
        f"[eased{k}][around{k}]blend=all_mode=divide[light{k}]",
        f"[colour{k}]format=gbrp[flat{k}]",
        f"[flat{k}][light{k}]blend=all_mode=multiply,lutrgb=r=val*{_BRIGHTEST}:g=val*{_BRIGHTEST}:b=val*{_BRIGHTEST}[painted{k}]",
        f"[under{k}][painted{k}][where{k}]maskedmerge,format=yuv420p[film{k}]",
    ]


def over(film, page, blend):
    """One picture of the film (RGB or RGBA) with the page (RGBA, the film's size) met by the blend, as RGB."""
    import cv2
    import numpy as np
    from PIL import Image

    under = np.asarray(film.convert("RGB"), np.float32) / 255
    drawn = np.asarray(page.convert("RGBA"), np.float32) / 255
    colour, alpha = drawn[..., :3], drawn[..., 3:]
    height = under.shape[0]
    if blend == "multiply":
        met = under * colour
    elif blend == "screen":
        met = 1 - (1 - under) * (1 - colour)
    elif blend == "overlay":
        met = np.where(under < 0.5, 2 * under * colour, 1 - 2 * (1 - under) * (1 - colour))
    elif blend == "soft_light":
        met = under + (2 * colour - 1) * under * (1 - under)
    elif blend == "blur":
        met = cv2.GaussianBlur(under, (0, 0), height / 60)
    elif blend == "paint":
        light = cv2.cvtColor(under, cv2.COLOR_RGB2GRAY)
        around = np.maximum(cv2.GaussianBlur(light, (0, 0), height / 20), 0.004)
        met = colour * np.clip(light / around, 0, _BRIGHTEST)[..., None]
    else:
        met = colour
    return Image.fromarray(np.clip((under + (met - under) * alpha) * 255 + 0.5, 0, 255).astype(np.uint8), "RGB")
