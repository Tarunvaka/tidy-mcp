from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook
from pptx import Presentation

from tidy_mcp.core import store
from tidy_mcp.core.cache import DescriptionCache
from tidy_mcp.core.executor import apply_plan
from tidy_mcp.core.extract import extract_text
from tidy_mcp.core.llm import PROMPT_VERSION, Describer, safe_name
from tidy_mcp.core.models import Description, FileInfo, FileKind, MoveAction
from tidy_mcp.core.planner import build_plan, find_duplicates
from tidy_mcp.core.scanner import TRASH_DIR, scan
from tidy_mcp.core.undo import undo


def fake_describe(info: FileInfo) -> Description:
    return Description(name=f"named_{info.path.stem}", category=info.kind.value.title(), summary="")


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_scan_skips_hidden_and_symlinks(messy):
    (messy / "link.txt").symlink_to(messy / "notes.txt")
    names = {f.path.name for f in scan(messy)}
    assert ".DS_Store" not in names
    assert "link.txt" not in names
    assert "notes.txt" in names


def test_scan_respects_limit(messy):
    assert len(scan(messy, limit=3)) == 3


def test_extract_reads_pdf_title_and_text(messy):
    files = {f.path.name: f for f in scan(messy)}
    assert "Lease Agreement" in extract_text(files["final_v3_real.pdf"])
    assert "Grocery list" in extract_text(files["Untitled-1.md"])
    assert extract_text(files["Docker.dmg"]) == ""


def test_extract_samples_first_sheet_only(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.append(["Part", "Stock", "Ordered"])
    sheet.append(["Gear", 0, False])
    for _ in range(4):
        sheet.append(["Rotor", None, 3])
    sheet.append(["Beyond sample"])
    book.create_sheet().append(["Other sheet"])
    book.save(tmp_path / "report.XLSX")

    info = scan(tmp_path)[0]
    sample = extract_text(info)
    assert sample.splitlines()[:2] == ["Part\tStock\tOrdered", "Gear\t0\tFalse"]
    assert "Rotor\t\t3" in sample
    assert "Beyond sample" not in sample and "Other sheet" not in sample
    assert extract_text(info, max_chars=4) == "Part"


def test_extract_slide_titles_and_text_once(tmp_path):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Workshop"
    slide.placeholders[1].text = "Fixture setup"
    blank = deck.slides.add_slide(deck.slide_layouts[6])
    table = blank.shapes.add_table(1, 2, 0, 0, 2000000, 500000).table
    table.cell(0, 0).text = "Part"
    table.cell(0, 1).text = "Stock"
    deck.slides.add_slide(deck.slide_layouts[5]).shapes.title.text = "Next steps"
    deck.save(tmp_path / "deck.pptx")
    info = scan(tmp_path)[0]
    assert extract_text(info).splitlines() == [
        "Workshop",
        "Fixture setup",
        "Part\tStock",
        "Next steps",
    ]
    assert extract_text(info, max_chars=8) == "Workshop"


def test_office_sample_limit_and_unreadable_files(tmp_path):
    book = Workbook()
    book.active.append(["X" * 5000])
    book.save(tmp_path / "large.xlsx")
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[5]).shapes.title.text = "X" * 5000
    deck.save(tmp_path / "large.pptx")
    for suffix in ("xlsx", "pptx"):
        (tmp_path / f"broken.{suffix}").write_bytes(b"not an Office file")
    files = scan(tmp_path)
    assert len(files) == 4
    for info in files:
        assert extract_text(info) == ("X" * 4000 if info.path.stem == "large" else "")


def test_plan_names_office_files_from_their_content(tmp_path, monkeypatch):
    book = Workbook()
    book.active.append(["Inventory"])
    book.save(tmp_path / "one.xlsx")
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[5]).shapes.title.text = "Orientation"
    deck.save(tmp_path / "two.pptx")
    before = snapshot(tmp_path)
    cache = DescriptionCache(Path(":memory:"))
    describer = Describer(cache=cache)
    files = scan(tmp_path)
    # A cached filename-only answer must not hide the new content sample.
    for info in files:
        prefix = f"{info.hash}|{info.path.name}|{describer.text_model}|{describer.vision_model}"
        cache.put(f"{prefix}|{PROMPT_VERSION}", fake_describe(info))
    calls = []

    def chat(*, messages, **kwargs):
        prompt = messages[0]["content"]
        calls.append(prompt)
        name = next(word for word in ("Inventory", "Orientation") if f"Content:\n{word}" in prompt)
        answer = Description(name=name, category="Documents", summary="").model_dump_json()
        return SimpleNamespace(message=SimpleNamespace(content=answer))

    monkeypatch.setattr(describer.client, "chat", chat)
    for _ in range(2):
        plan = build_plan(tmp_path, files, describer.describe)
        assert {m.destination.name for m in plan.moves} == {"Inventory.xlsx", "Orientation.pptx"}
    assert len(calls) == 2
    assert snapshot(tmp_path) == before


def test_duplicates_are_found(messy):
    groups = find_duplicates(scan(messy))
    assert sorted(len(g) for g in groups) == [2, 2]


def test_plan_trashes_duplicates_and_stale_installers(messy):
    plan = build_plan(messy, scan(messy), fake_describe)
    trashed = {m.source.name for m in plan.moves if m.action == MoveAction.TRASH}
    assert {"Docker.dmg", "zoom_installer.pkg"} <= trashed
    assert len(trashed) == 4
    assert all(m.destination.parent.name == TRASH_DIR for m in plan.moves if m.action == "trash")


def test_plan_does_not_touch_disk(messy):
    before = snapshot(messy)
    build_plan(messy, scan(messy), fake_describe)
    assert snapshot(messy) == before


def test_plan_resolves_name_collisions(messy):
    plan = build_plan(
        messy, scan(messy), lambda f: Description(name="same", category="X", summary="")
    )
    dests = [m.destination for m in plan.moves]
    assert len(dests) == len(set(dests))


def test_plan_ignores_categories_escaping_root(messy):
    evil = Description(name="x", category="../../etc", summary="")
    plan = build_plan(messy, scan(messy), lambda f: evil)
    assert all(m.destination.resolve().is_relative_to(messy) for m in plan.moves)


def test_apply_then_undo_restores_everything(messy):
    before = snapshot(messy)
    plan = build_plan(messy, scan(messy), fake_describe)
    store.save_plan(plan)

    done = apply_plan(plan)
    assert len(done) == len(plan.moves)
    after = snapshot(messy)
    assert sorted(after.values()) == sorted(before.values())  # nothing deleted
    assert after != before

    undo(plan.id)
    assert snapshot(messy) == before
    assert {p.name for p in messy.iterdir() if p.is_dir()} == set()


def test_describer_falls_back_when_ollama_is_down(messy):
    describer = Describer(host="http://127.0.0.1:9")
    info = next(f for f in scan(messy) if f.kind == FileKind.DOCUMENT)
    desc = describer.describe(info)
    assert desc.name == info.path.stem
    assert desc.category == "Documents"


def test_safe_name():
    assert safe_name("2026/06 Amazon: receipt?") == "202606_Amazon_receipt"
    assert safe_name("../..") == ""


def test_invented_dates_are_dropped():
    from tidy_mcp.core.llm import _drop_invented_dates

    assert (
        _drop_invented_dates("2023-10-05_Meeting_notes", "notes.txt\nship tidy") == "Meeting_notes"
    )
    assert (
        _drop_invented_dates("2026-10-02_KeyError", "Screenshot 2026-10-02 at 11.04.12.png")
        == "2026-10-02_KeyError"
    )
    assert _drop_invented_dates("Invoice_2025-01-31", "Due 2025.01.31") == "Invoice_2025-01-31"


def test_file_named_like_a_folder_does_not_block_it(messy):
    (messy / "OTHER").write_bytes(b"x")
    plan = build_plan(
        messy, scan(messy), lambda f: Description(name="n", category="Other", summary="")
    )
    store.save_plan(plan)
    apply_plan(plan)
    undo(plan.id)
    assert (messy / "OTHER").read_bytes() == b"x"


def test_empty_plan_can_be_undone(tmp_path, monkeypatch):
    monkeypatch.setenv("TIDY_HOME", str(tmp_path / "home"))
    (tmp_path / "empty").mkdir()
    plan = build_plan(tmp_path / "empty", [], fake_describe)
    store.save_plan(plan)
    apply_plan(plan)
    assert undo(plan.id) == []


def test_category_rules(tmp_path):
    from datetime import datetime

    from tidy_mcp.core.llm import _clean

    def info(name, kind):
        return FileInfo(
            path=tmp_path / name, kind=kind, size=1, modified=datetime.now().astimezone(), hash="h"
        )

    shot = info("Screenshot 2026-10-11 at 09.12.44.png", FileKind.IMAGE)
    assert _clean(Description(name="e", category="Code", summary=""), shot).category == (
        "Screenshots/Code"
    )
    assert _clean(Description(name="e", category="Work", summary=""), shot).category == (
        "Screenshots"
    )
    photo = info("image (7).png", FileKind.IMAGE)
    assert _clean(Description(name="w", category="Code", summary=""), photo).category == "Images"
    code = info("a.py", FileKind.CODE)
    assert _clean(Description(name="a", category="Code", summary=""), code).category == "Code"
