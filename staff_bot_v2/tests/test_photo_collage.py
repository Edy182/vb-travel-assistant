"""The collage of an option's photos (`photo_collage`): what is kept as a reference, how the picture is composed, and the signed address. No network: the photos are generated in memory."""
import io

import pytest
from PIL import Image

from staff_bot_v2 import photo_collage

UUID = "e81ca247-946d-48da-aa49-7f2973ddbf35"
XIINBAL = "https://cdn.travelconline.com/images/fit-in/2000x0/filters:quality(75):strip_metadata():format(webp)/https%3A%2F%2Fstatic-images.webbeds.com%2F0%2Fimage%2F71880b0f-73c8-427f-9723-2d9ccc510d7e.jpg"
TINN_MAIN = "https://img.cdnpth.com/media/319888/3a3d4529-d25b-45a1-bc1a-5557d55b7bdc_main.jpg?tx=g_auto,w_255,h_227,c_fill"
TINN_ROOM = "https://img.cdnpth.com/media/6rIYUNK-7sXTQzGar5Knnfzni9o=/720x480/04/43/29/04432906.jpg"


def picture(color, fmt="JPEG", size=(900, 600)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, fmt)
    return out.getvalue()


class Reply:
    def __init__(self, data, status=200, content_type="image/jpeg"):
        self.status_code, self.headers, self.content, self.raw = status, {"content-type": content_type}, data, None


def fake_get(table):
    """`requests.get` that answers from {url: Reply}; an address that is not in the table is a failure."""
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        if url not in table:
            raise OSError("not reachable")
        return table[url]
    get.calls = calls
    return get


def test_only_the_shapes_of_the_portals_own_photos_are_kept_and_rewritten_to_the_size_the_collage_needs():
    assert photo_collage.normalize(UUID) == UUID
    assert photo_collage.normalize(XIINBAL) == XIINBAL.replace("2000x0", "900x0")
    assert photo_collage.normalize(TINN_MAIN) == "https://img.cdnpth.com/media/319888/3a3d4529-d25b-45a1-bc1a-5557d55b7bdc_main.jpg?tx=g_auto,w_900,h_600,c_fill"
    assert photo_collage.normalize(TINN_ROOM) == TINN_ROOM
    for bad in (None, 5, "", "not-an-id", "https://evil.example/x.jpg", "http://img.cdnpth.com/media/x.jpg", "https://img.cdnpth.com.evil.example/media/x.jpg", "https://img.cdnpth.com/other/x.jpg",
                XIINBAL.replace("static-images.webbeds.com", "evil.example"), XIINBAL.replace("https://cdn.travelconline.com", "https://evil.example"), "x" * 500):
        assert photo_collage.normalize(bad) is None, bad
    assert photo_collage.clean([UUID, UUID, XIINBAL, "junk", TINN_ROOM], limit=3) == [UUID, XIINBAL.replace("2000x0", "900x0"), TINN_ROOM]
    assert photo_collage.clean("not a list") == []
    assert photo_collage.url_of(UUID) == f"https://media.staticontent.com/media/pictures/{UUID}/1200x800"


@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_the_collage_is_one_jpeg_of_the_fixed_size_with_as_many_photos_as_could_be_read(count):
    refs = [TINN_ROOM.replace("04432906", f"0443290{n}") for n in range(count)]
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
    get = fake_get({photo_collage.url_of(ref): Reply(picture(colors[n])) for n, ref in enumerate(refs)})
    data = photo_collage.compose(refs, get=get)
    image = Image.open(io.BytesIO(data))
    assert image.format == "JPEG" and image.size == photo_collage.SIZE
    assert all(kwargs["allow_redirects"] is False for _, kwargs in get.calls)                      # no redirects are followed
    left_top = image.getpixel((100, 100))
    assert left_top[0] > 200 and left_top[1] < 60                                                  # the first photo (red) is at the top left


def test_a_photo_that_cannot_be_read_is_skipped_and_the_next_one_takes_its_place_and_none_readable_is_none():
    refs = [f"https://img.cdnpth.com/media/x/{n}.jpg" for n in range(6)]
    table = {refs[0]: Reply(picture((10, 10, 10))), refs[1]: Reply(b"not an image"), refs[2]: Reply(b"", 404, "text/html"), refs[3]: Reply(picture((20, 20, 20)), content_type="text/html"),
             refs[4]: Reply(picture((30, 30, 30))), refs[5]: Reply(picture((40, 40, 40)))}
    data = photo_collage.compose(refs, get=fake_get(table))
    assert Image.open(io.BytesIO(data)).size == photo_collage.SIZE                                   # two good ones made a collage of two
    assert photo_collage.compose(refs, get=fake_get({})) is None
    assert photo_collage.compose(["https://evil.example/a.jpg"], get=fake_get({"https://evil.example/a.jpg": Reply(picture((1, 2, 3)))})) is None   # not a reference: never fetched


def test_a_photo_bigger_than_the_cap_is_not_used():
    ref = "https://img.cdnpth.com/media/x/big.jpg"
    assert photo_collage.compose([ref], get=fake_get({ref: Reply(b"0" * (photo_collage.MAX_BYTES + 1))})) is None


def test_the_signed_address_carries_the_franchise_the_search_and_the_option_and_nothing_else_works(monkeypatch):
    monkeypatch.setenv("DOWNLOAD_LINK_SECRET", "a-long-enough-test-secret")
    url = photo_collage.photo_url("https://bot.example.com/", 7, 123, 2)
    assert url.startswith("https://bot.example.com/foto/") and url.endswith(".jpg")
    token = url.rsplit("/", 1)[1][:-4]
    assert photo_collage.read_photo_token(token) == (7, 123, 2)
    assert photo_collage.read_photo_token(token[:-2] + "xx") is None and photo_collage.read_photo_token("garbage") is None and photo_collage.read_photo_token("") is None
    monkeypatch.setattr(photo_collage, "VALID_SECONDS", -1)
    assert photo_collage.read_photo_token(token) is None                                             # expired
