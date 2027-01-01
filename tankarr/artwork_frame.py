"""One frame for every cover: 2:3, filled to the edges.

Catalogues and archives carry covers of many shapes. A small difference is
cropped away from the two longer sides. A cover of a very different shape,
such as a landscape book, stays whole and its edges continue out of focus.
"""

from __future__ import annotations

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

# The part of the image that a centred crop may remove. It covers the usual
# book formats, from narrow paperbacks to 3:4 albums, and leaves titles whole.
MAX_CROP = 0.13

# Compression draws faint noise on a flat margin close to the cover, never more
# than one block of 16 pixels away from it.
_FLAT = 5
_NOISE = 40
_BLOCK = 16
_SAME_COLOUR = 12.0


def fill_frame(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Render an RGB image on the whole frame without empty margins."""

    width, height = size
    shape = (image.width / image.height) / (width / height)
    if 1 - min(shape, 1 / shape) <= MAX_CROP:
        return ImageOps.fit(image, size, Image.Resampling.LANCZOS)
    with ImageOps.contain(image, size, Image.Resampling.LANCZOS) as whole:
        left, top = (width - whole.width) // 2, (height - whole.height) // 2
        frame = Image.new("RGB", size)
        frame.paste(whole, (left, top))
        # The image mirrored outwards continues its own colours at every edge.
        mirror = ImageOps.flip(whole) if top else ImageOps.mirror(whole)
        with mirror:
            for step in (-1, 1):
                x, y = left, top
                while -whole.width < x < width and -whole.height < y < height:
                    x, y = (
                        (x, y + step * whole.height)
                        if top
                        else (
                            x + step * whole.width,
                            y,
                        )
                    )
                    frame.paste(mirror, (x, y))
        with frame.filter(ImageFilter.GaussianBlur(max(size) / 60)) as soft:
            frame.paste(soft)
        frame.paste(whole, (left, top))
    return frame


def without_padding(image: Image.Image) -> Image.Image:
    """Cut the margins that earlier versions added around stored covers.

    Those margins are recognisable: flat, of equal size on opposite sides and
    in the average colour of the image between them. Anything else is part of
    the cover and stays.
    """

    clean, noisy = _margins(image, _FLAT), _margins(image, _NOISE)
    margins = [min(b, a + _BLOCK) for a, b in zip(clean, noisy, strict=True)]
    shares = [margin / side for margin, side in zip(margins, image.size, strict=True)]
    # Covers were padded on one pair of sides only: try the larger one first.
    for axis in sorted((0, 1), key=shares.__getitem__, reverse=True):
        if margins[axis] < 2 or shares[axis] > 0.4:
            continue
        # One more pixel: the line between margin and cover is a blend of both.
        left, top = (margins[axis] + 1, 0) if axis == 0 else (0, margins[axis] + 1)
        content = image.crop((left, top, image.width - left, image.height - top))
        average = ImageStat.Stat(content).mean
        colour = image.getpixel((0, 0))
        if all(
            abs(a - b) <= _SAME_COLOUR for a, b in zip(average, colour, strict=True)
        ):
            return content
        content.close()
    return image


def _margins(image: Image.Image, tolerance: int) -> tuple[int, int]:
    """Width that both sides, and height that top and bottom, keep flat."""

    with Image.new("RGB", image.size, image.getpixel((0, 0))) as flat:
        with ImageChops.difference(image, flat) as difference:
            red, green, blue = difference.split()
            strongest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
            box = strongest.point(
                lambda value: 255 if value > tolerance else 0
            ).getbbox()
    if box is None:
        return 0, 0
    left, top, right, bottom = box
    return min(left, image.width - right), min(top, image.height - bottom)
