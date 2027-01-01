"""HDR footage shown as the ordinary picture the film is.

Phones film in HDR unless told not to, and Clipen refused such a shot at the preview: a film cut from an iPhone's
footage could neither be watched nor exported. The film stays an ordinary (SDR, BT.709) one; each HDR shot is
brought to it on its way in. FFmpeg has a filter for this only in some builds (zscale), and Homebrew's is not one of
them, so it is written out with filters every build has.
"""

from __future__ import annotations

HLG, PQ = "arib-std-b67", "smpte2084"
TRANSFERS = (HLG, PQ)
# The brightness of a white page in HDR footage, and the brightest that is told apart, in nits (BT.2408).
_WHITE, _PEAK = 203, 1000
_TIMES = _PEAK / _WHITE
# Up to this share of white the picture is left as it is; from there to the peak it is folded into what is left.
_KNEE = 0.5


def _linear(transfer: str) -> str:
    """A channel as filmed, to its share of the peak brightness."""
    e = "(val/maxval)"
    if transfer == HLG:
        scene = f"if(lte({e},0.5),{e}*{e}/3,(exp(({e}-0.55991073)/0.17883277)+0.28466892)/12)"
        return f"maxval*pow({scene},1.2)"
    p = f"pow({e},1/78.84375)"
    nits = f"10000*pow(max({p}-0.8359375,0)/(18.8515625-18.6875*{p}),1/0.1593017578125)"
    return f"maxval*min(1,{nits}/{_PEAK})"


def _shown() -> str:
    """A channel's share of the peak brightness, to what a screen is given for it."""
    j, p = _KNEE, _TIMES
    a = -j * j * (p - 1) / (j * j - 2 * j + p)
    b = (j * j - 2 * j * p + p) / (p - 1)
    k = (b * b + 2 * b * j + j * j) / (b - a)
    light = f"(val/maxval*{p:.6f})"
    folded = f"if(lte({light},{j}),{light},{k:.6f}*({light}+{a:.6f})/({light}+{b:.6f}))"
    return f"maxval*st(1,min(1,{folded}))*0+maxval*if(lte(ld(1),0.0031308),12.92*ld(1),1.055*pow(ld(1),1/2.4)-0.055)"


def to_sdr(transfer: str | None, *, full_range: bool = False) -> str:
    """Filters to go after others on an HDR picture, a comma ahead of them; nothing for any other picture."""
    if transfer not in TRANSFERS:
        return ""
    linear, shown = _linear(transfer), _shown()
    each = lambda expression: ":".join(f"{channel}='{expression}'" for channel in "rgb")
    # What each of the film's colours takes of the footage's wider ones (BT.2020 to BT.709).
    mix = "rr=1.6605:rg=-0.5876:rb=-0.0728:gr=-0.1246:gg=1.1329:gb=-0.0083:br=-0.0182:bg=-0.1006:bb=1.1187"
    return (
        f",scale=in_color_matrix=bt2020:in_range={'full' if full_range else 'limited'}:out_range=full,format=gbrp16le,"
        f"lutrgb={each(linear)},colorchannelmixer={mix},lutrgb={each(shown)},"
        "scale=in_range=full:out_color_matrix=bt709:out_range=limited,"
        "format=yuv420p,setparams=range=limited:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
    )


def of(source, stream: int) -> str:
    """to_sdr for one picture of opened footage, as it was probed when it was added."""
    colors = getattr(source, "colors", {}).get(stream, {})
    return to_sdr(colors.get("color_transfer"), full_range=colors.get("color_range") == "pc")
