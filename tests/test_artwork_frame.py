"""Every cover fills the same 2:3 frame, whatever the shape of its source."""

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageOps, ImageStat

from tankarr.artwork_frame import fill_frame, without_padding
from tankarr.artwork_thumbnails import (
    ARTWORK_THUMBNAIL_VERSION,
    SUPPORTED_ARTWORK_THUMBNAIL_WIDTHS,
    _render_thumbnail,
)
from tankarr.metadata.service import CANONICAL_ARTWORK_DIMENSIONS, ArtworkStore
from tankarr.reader_app import library_item

FRAME = CANONICAL_ARTWORK_DIMENSIONS


def cover(size: tuple[int, int]) -> Image.Image:
    """A drawing of large coloured areas that reaches every edge."""

    image = Image.new("RGB", (4, 6))
    image.putdata(
        [(40 + n * 53 % 200, 30 + n * 97 % 210, 20 + n * 31 % 220) for n in range(24)]
    )
    return image.resize(size, Image.Resampling.NEAREST)


def padded(image: Image.Image) -> Image.Image:
    """What earlier versions stored: the whole cover on its average colour."""

    average = tuple(int(value) for value in ImageStat.Stat(image).mean)
    frame = Image.new("RGB", FRAME, average)
    whole = ImageOps.contain(image, FRAME, Image.Resampling.LANCZOS)
    frame.paste(whole, ((1000 - whole.width) // 2, (1500 - whole.height) // 2))
    content = BytesIO()
    frame.save(content, format="JPEG", quality=90)
    return Image.open(content).convert("RGB")


def edges_are_drawn(image: Image.Image) -> bool:
    width, height = image.size
    return all(
        max(ImageStat.Stat(image.crop(box)).stddev) > 2
        for box in (
            (0, 0, width, 1),
            (0, height - 1, width, height),
            (0, 0, 1, height),
            (width - 1, 0, width, height),
        )
    )


@pytest.mark.parametrize("size", [(690, 1000), (640, 1000), (750, 1000), (1000, 1500)])
def test_book_formats_are_cropped_to_the_frame(size):
    filled = fill_frame(cover(size), FRAME)

    assert filled.size == FRAME
    assert edges_are_drawn(filled)


@pytest.mark.parametrize("size", [(1400, 900), (400, 1400)])
def test_a_very_different_shape_stays_whole(size):
    image = cover(size)
    filled = fill_frame(image, FRAME)
    whole = ImageOps.contain(image, FRAME, Image.Resampling.LANCZOS)
    left, top = (1000 - whole.width) // 2, (1500 - whole.height) // 2

    assert filled.size == FRAME
    assert edges_are_drawn(filled)
    box = (left, top, left + whole.width, top + whole.height)
    assert filled.crop(box).tobytes() == whole.tobytes()


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((690, 1000), (1000, 1449)),
        ((640, 1000), (960, 1500)),
        ((1400, 900), (1000, 643)),
    ],
)
def test_the_margins_of_stored_covers_are_removed(size, expected):
    content = without_padding(padded(cover(size)))

    # A compression block may go with the margin, never a visible part.
    assert expected[0] - 36 <= content.width <= expected[0] + 1
    assert expected[1] - 36 <= content.height <= expected[1] + 1


def test_a_printed_border_stays():
    image = Image.new("RGB", FRAME, "white")
    image.paste(cover((800, 1300)), (100, 100))

    assert without_padding(image).size == FRAME


def test_a_cover_of_one_colour_stays():
    assert without_padding(Image.new("RGB", FRAME, "navy")).size == FRAME


def test_new_covers_are_stored_without_margins():
    content = BytesIO()
    cover((690, 1000)).save(content, format="PNG")

    prepared = ArtworkStore._prepare_image(content.getvalue())

    with Image.open(BytesIO(prepared["content"])) as stored:
        assert stored.size == FRAME
        assert edges_are_drawn(stored.convert("RGB"))
    assert (prepared["source_width"], prepared["source_height"]) == (690, 1000)


@pytest.mark.parametrize("width", sorted(SUPPORTED_ARTWORK_THUMBNAIL_WIDTHS))
def test_thumbnails_share_one_shape_and_lose_old_margins(tmp_path: Path, width):
    source = tmp_path / "stored.jpg"
    padded(cover((690, 1000))).save(source, quality=90)

    _render_thumbnail(source, tmp_path / "thumbnail.webp", width)

    with Image.open(tmp_path / "thumbnail.webp") as thumbnail:
        assert thumbnail.size == (width, width * 3 // 2)
        assert edges_are_drawn(thumbnail.convert("RGB"))


def test_readers_ask_again_for_a_new_rendering(monkeypatch):
    series = {"id": "series", "downloaded_count": 1, "artwork_sha256": "a" * 64}
    before = library_item(series)["cover_revision"]

    monkeypatch.setattr("tankarr.reader_app.ARTWORK_THUMBNAIL_VERSION", 99)

    assert len(before) == 64
    assert library_item(series)["cover_revision"] != before
    assert "cover_revision" not in library_item({**series, "artwork_sha256": None})


def test_the_web_pages_name_the_same_rendering():
    page = Path(__file__).parents[1] / "frontend" / "src" / "components.tsx"

    assert (
        f"const THUMBNAIL_RENDERING = {ARTWORK_THUMBNAIL_VERSION};"
        in page.read_text(encoding="utf-8")
    )
