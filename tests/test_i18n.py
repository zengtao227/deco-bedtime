import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import deco_bedtime
from deco_bedtime.access import AccessControl
from deco_bedtime.i18n import ENGLISH, translate
from deco_bedtime.storage import init_db
from deco_bedtime.web import DAY_NAMES, create_app

MAC, LOOSE = "02-00-00-00-00-01", "02-00-00-00-00-02"
CHINESE = re.compile(r"[\u4e00-\u9fff]")
SOURCE = Path(deco_bedtime.__file__).parent


@pytest.fixture
def client(tmp_path):
    db_path = str(tmp_path / "test.sqlite3")
    init_db(db_path)
    control = AccessControl(
        db_path, lambda *_: None, lambda _: None, ZoneInfo("Europe/Berlin")
    )
    control.add(MAC, "Tablet", "Anna")
    control.add(LOOSE, "Console")
    control.add_holiday("Anna", "2099-07-01", "2099-08-01")
    app = create_app(control, lambda: [], "right-password", "/kids")
    client = app.test_client()
    client.post("/kids/login", data={"password": "right-password"})
    return client


def test_every_text_has_an_english_version():
    used = set(DAY_NAMES)
    for path in SOURCE.glob("templates/*.html"):
        used |= set(re.findall(r'_\("([^"]+)"', path.read_text()))
    used |= set(re.findall(r'\b_\("([^"]+)"', (SOURCE / "web.py").read_text()))
    access = (SOURCE / "access.py").read_text()
    used |= set(re.findall(r'ValueError\("([^"]+)"\)', access))
    used |= set(re.findall(r'"(\[上网时间\][^"]+)"', access))
    assert used - ENGLISH.keys() == set()
    assert ENGLISH.keys() - used <= {"今天", "明天"}


def test_translations_keep_the_same_placeholders():
    for chinese, english in ENGLISH.items():
        names = [set(re.findall(r"{(\w+)}", text)) for text in (chinese, english)]
        assert names[0] == names[1], chinese


@pytest.mark.parametrize(
    "path",
    ["", "?who=Anna", "?who=", "/add", f"/device/{MAC}", "/holiday/Anna", "/manifest.json"],
)
def test_english_pages_have_no_chinese(client, path):
    page = client.get("/kids" + path).get_data(as_text=True)
    page = page.replace(">中文</a>", "")
    assert not CHINESE.search(re.sub(r"/\*.*?\*/", "", page))


def test_language_follows_browser_until_chosen(client):
    chinese = {"Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
    assert "添加设备" in client.get("/kids", headers=chinese).text
    assert "Add device" in client.get("/kids", headers={"Accept-Language": "de"}).text
    assert client.get("/kids/language/en").status_code == 303
    assert "Add device" in client.get("/kids", headers=chinese).text
    client.post("/kids/login", data={"password": "right-password"})
    assert "Add device" in client.get("/kids", headers=chinese).text
    assert client.get("/kids/language/xx").status_code == 404


def test_devices_without_a_person_have_their_own_tab(client):
    assert "Console" in client.get("/kids?who=").text
    assert "Console" not in client.get("/kids?who=Anna").text


def test_names_are_escaped():
    assert translate("en", "{person} 的假期", person="{x}<b>") == "Holidays: {x}<b>"
