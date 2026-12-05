import base64
import io
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from diary import MENU_PHOTO_TILES, recommendation_picture
from next_meal import STARTER_MENUS
from nutrition import ImageInputError, prepare_image


def test_phone_photo_over_pixel_limit_has_actionable_error_even_if_file_is_small():
    photo = io.BytesIO()
    with Image.new("L", (6000, 4000)) as camera_image:
        camera_image.save(photo, "JPEG")
    assert len(photo.getvalue()) < 8 * 1024**2
    with pytest.raises(ImageInputError, match="20 ล้านพิกเซล"):
        prepare_image(photo.getvalue())


def test_bad_photo_and_oversize_file_give_different_feedback():
    with pytest.raises(ImageInputError, match="เปิดรูปนี้ไม่ได้"):
        prepare_image(b"")
    with pytest.raises(ImageInputError, match="8 MB"):
        prepare_image(bytes(8 * 1024**2 + 1))


class Images(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.sources = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.sources.append(dict(attrs)["src"])


def test_every_starter_shows_its_own_decodable_local_picture():
    names = [name for row in MENU_PHOTO_TILES for name in row]
    assert set(names) == {meal["menu_name"] for meal in STARTER_MENUS}
    import json

    credits_file = Path(__file__).resolve().parents[1] / "assets" / "next-meal-photo-credits.json"
    credits = json.loads(credits_file.read_text(encoding="utf-8"))
    assert list(credits) == names
    thumbs = set()
    for name in names:
        html = recommendation_picture(name)
        src, = Images(html).sources
        assert "ภาพประกอบ" in html and name in html and src.startswith("data:image/webp;base64,")
        assert credits[name]["source"] in html
        assert credits[name]["license_url"] in html
        raw = base64.b64decode(src.split(",", 1)[1], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            assert image.width >= 120 and image.height >= 90
        thumbs.add(raw)
    assert len(thumbs) == 12


def test_owner_photo_takes_priority_with_catalog_and_unknown_fallbacks():
    name = "ข้าวไก่ย่าง"
    out = io.BytesIO()
    Image.new("RGB", (10, 10), "red").save(out, "JPEG")
    valid = base64.b64encode(out.getvalue()).decode("ascii")
    src, = Images(recommendation_picture(name, saved_jpeg=valid)).sources
    assert src == "data:image/jpeg;base64," + valid
    assert "ภาพประกอบ" in recommendation_picture(name, saved_jpeg="invalid")
    assert "ยังไม่มีรูป" in recommendation_picture("Unknown", demo_filename="../../secrets.toml")
    assert "ภาพจากสมุดสาธิต" in recommendation_picture("Apple", demo_filename="apple.png")


def test_recommendation_photos_are_not_resolved_until_displayed():
    from public_storage import PersonalStore
    app_file = Path(__file__).resolve().parents[1] / "app.py"
    with patch.object(PersonalStore, "recommendation_photos", side_effect=AssertionError("private lookup")):
        app = AppTest.from_file(str(app_file)).run()
        assert not app.exception
        app.toggle(key="next_meal_demo-user").set_value(True).run()
        assert not app.exception
        cards = next(el.proto.body for el in app.get("html") if "สามเมนูสำหรับมื้อถัดไป" in el.proto.body)
        assert len(Images(cards).sources) == 3
