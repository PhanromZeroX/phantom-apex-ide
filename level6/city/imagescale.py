"""Phantom City Image Scaler — hub tool `scale_image` (added 2026-12-06,
Kaream's order: "just create a algorithm made upscaler").

Scales one image inside the sandbox, up or down, and — the part a
plain scaler cannot do — carries a Sparrow/Starling XML atlas with
it: when a same-basename .xml sits beside the PNG, every SubTexture
rectangle and frame offset is multiplied by the exact realized scale
factor, so the sheet still loads in Psych Engine after scaling.

The pixel engine is plain PIL Lanczos resampling, up and down
(Kaream's correction, 2026-12-06: "you don't need the ML part since
it's just upscaling images to 4k — I meant XML"). The exact XML
atlas scaling is the point of the tool; the receipt's engine field
says "lanczos", always, because that is what made the pixels.

Targets (args.target, or args.scale / args.width / args.height):
  "2x" / "0.5x"   a uniform factor
  "3840x2160"     an exact size
  "4k" / "uhd"    fit inside 3840x2160, aspect preserved
                  (3840 on the long edge for ordinary shapes)

Refusals are ValueErrors with plain reasons (the hub wraps them as
honest failures): missing file, unsupported image type, an atlas
whose imagePath or size disagrees with the PNG (a mismatched pair),
an unparsable atlas, an unsupported target, a no-op size.

The hub passes its own sandbox resolver in, so every path this
module touches is sandbox-checked by the same law as read_text_file.
"""

import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
_NAMED_FITS = {"4k": (3840, 2160), "uhd": (3840, 2160)}


def _lanczos(src_img, size):
    return src_img.resize(size, Image.LANCZOS)


def _target_size(args, in_w, in_h):
    """Resolve the requested target to (out_w, out_h, label).

    Raises ValueError on an unsupported or missing target.
    """
    target = args.get("target")
    if target is not None:
        t = str(target).strip().lower()
        if t in _NAMED_FITS:
            box_w, box_h = _NAMED_FITS[t]
            f = min(box_w / in_w, box_h / in_h)
            return max(1, round(in_w * f)), max(1, round(in_h * f)), t
        if t.endswith("x") and t.count("x") == 1:
            try:
                f = float(t[:-1])
            except ValueError:
                f = None
            if f is not None and f > 0:
                return max(1, round(in_w * f)), max(1, round(in_h * f)), t
        if t.count("x") == 1:
            w_txt, h_txt = t.split("x")
            try:
                out_w, out_h = int(w_txt), int(h_txt)
            except ValueError:
                out_w = out_h = None
            if out_w and out_h and out_w > 0 and out_h > 0:
                return out_w, out_h, t
        raise ValueError(
            f"unsupported target '{target}': use a factor ('2x', '0.5x'), "
            "an exact size ('3840x2160'), or '4k'"
        )
    if args.get("scale") is not None:
        try:
            f = float(args["scale"])
        except (TypeError, ValueError):
            raise ValueError("scale must be a number")
        if f <= 0:
            raise ValueError("scale must be positive")
        return max(1, round(in_w * f)), max(1, round(in_h * f)), f"{f:g}x"
    width, height = args.get("width"), args.get("height")
    if width is not None or height is not None:
        try:
            out_w = int(width) if width is not None else None
            out_h = int(height) if height is not None else None
        except (TypeError, ValueError):
            raise ValueError("width/height must be whole numbers")
        if out_w is not None and (out_w <= 0):
            raise ValueError("width must be positive")
        if out_h is not None and (out_h <= 0):
            raise ValueError("height must be positive")
        if out_w is None:
            out_w = max(1, round(in_w * (out_h / in_h)))
        if out_h is None:
            out_h = max(1, round(in_h * (out_w / in_w)))
        return out_w, out_h, f"{out_w}x{out_h}"
    raise ValueError(
        "scale_image needs a target: args.target ('2x', '0.5x', "
        "'3840x2160', '4k'), args.scale, or args.width/args.height"
    )


def _scale_int(value, factor):
    """One atlas number, scaled and rounded the one consistent way."""
    return int(round(value * factor))


def _load_atlas(xml_path, png_name, in_w, in_h):
    """Parse and pair-check a Sparrow atlas. Returns the tree root.

    A pair is mismatched — refused — when the atlas names a
    different image than the PNG beside it, or declares a sheet
    size that disagrees with the PNG's real size.
    """
    try:
        tree = ET.parse(xml_path)
    except ET.ParseError as exc:
        raise ValueError(f"the atlas beside the image does not parse: {exc}")
    root = tree.getroot()
    if root.tag != "TextureAtlas":
        raise ValueError(
            f"the atlas beside the image is a <{root.tag}>, not a TextureAtlas"
        )
    image_path = root.get("imagePath")
    if image_path and Path(image_path).name != png_name:
        raise ValueError(
            f"mismatched pair: the atlas names '{image_path}' but the "
            f"image beside it is '{png_name}'"
        )
    for attr, real in (("width", in_w), ("height", in_h)):
        declared = root.get(attr)
        if declared is not None:
            try:
                declared_n = int(declared)
            except ValueError:
                raise ValueError(f"the atlas declares a non-numeric {attr}")
            if declared_n != real:
                raise ValueError(
                    f"mismatched pair: the atlas declares {attr}={declared_n} "
                    f"but the image is {real}"
                )
    return tree, root


def _scale_atlas(root, fx, fy, out_w, out_h, out_png_name):
    """Scale every SubTexture by the realized factors, in place."""
    if root.get("width") is not None:
        root.set("width", str(out_w))
    if root.get("height") is not None:
        root.set("height", str(out_h))
    if root.get("imagePath"):
        root.set("imagePath", out_png_name)
    count = 0
    for sub in root.iter("SubTexture"):
        for attr in ("x", "width", "frameX", "frameWidth"):
            if sub.get(attr) is not None:
                sub.set(attr, str(_scale_int(float(sub.get(attr)), fx)))
        for attr in ("y", "height", "frameY", "frameHeight"):
            if sub.get(attr) is not None:
                sub.set(attr, str(_scale_int(float(sub.get(attr)), fy)))
        count += 1
    return count


def scale_image(args, resolve_path):
    """The hub builtin's body. resolve_path is hub._sandbox_path:
    a sandbox-relative path in, a checked absolute Path out.

    Returns the receipt dict the hub hands back as the tool result.
    """
    raw = str(args.get("path") or "").strip()
    if not raw:
        raise ValueError("scale_image needs args.path (a sandbox-relative image path)")
    src = resolve_path(raw)
    if not src.is_file():
        raise ValueError(f"no such image in the sandbox: {raw}")
    if src.suffix.lower() not in _IMAGE_EXTS:
        raise ValueError(
            f"unsupported image type '{src.suffix}': the Image Scaler "
            "takes png, jpg, jpeg, webp or bmp"
        )
    try:
        img = Image.open(src)
        img.load()
    except Exception as exc:
        raise ValueError(f"the image does not open: {exc}")
    in_w, in_h = img.size

    out_w, out_h, label = _target_size(args, in_w, in_h)
    if (out_w, out_h) == (in_w, in_h):
        raise ValueError(
            f"the image is already {in_w}x{in_h} — the requested "
            f"target '{label}' changes nothing"
        )
    fx, fy = out_w / in_w, out_h / in_h

    # The atlas, when one sits beside the image, is checked BEFORE
    # any pixels move: a mismatched pair refuses the whole job.
    xml_src = src.with_suffix(".xml")
    tree = root = None
    if xml_src.is_file():
        tree, root = _load_atlas(xml_src, src.name, in_w, in_h)

    # Output paths: beside the input, stem + suffix, unless named.
    if args.get("output"):
        out_png = resolve_path(str(args["output"]))
        if out_png.suffix.lower() not in _IMAGE_EXTS:
            raise ValueError("the output path must end in an image extension")
    else:
        out_png = src.with_name(f"{src.stem}_{label}{src.suffix}")
    out_xml = out_png.with_suffix(".xml") if tree is not None else None

    result = _lanczos(img, (out_w, out_h))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    result.save(out_png)

    atlas_info = None
    if tree is not None:
        frames = _scale_atlas(root, fx, fy, out_w, out_h, out_png.name)
        tree.write(out_xml, encoding="UTF-8", xml_declaration=True)
        atlas_info = {
            "source": xml_src.name,
            "output": out_xml.name,
            "frames": frames,
            "factor_x": fx,
            "factor_y": fy,
        }

    receipt = {
        "input": raw,
        "output": out_png.name,
        "output_path": str(out_png),
        "input_size": [in_w, in_h],
        "output_size": [out_w, out_h],
        "scale": [fx, fy],
        "target": label,
        "engine": "lanczos",
        "atlas": atlas_info,
    }
    return receipt
