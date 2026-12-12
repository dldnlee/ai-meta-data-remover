import io

from PIL import Image

from ai_meta_remover.cli import main


def write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_default_writes_clean_copy_and_keeps_original(tmp_path, png_ai, capsys):
    src = write(tmp_path, "a.png", png_ai)
    assert main([str(src)]) == 0
    assert src.read_bytes() == png_ai
    out = tmp_path / "a.clean.png"
    assert out.exists() and b"Negative prompt" not in out.read_bytes()
    assert "AI-related" in capsys.readouterr().out
    # second run: skip existing output; and never re-clean *.clean.png
    assert main([str(tmp_path)]) == 0
    assert not (tmp_path / "a.clean.clean.png").exists()


def test_existing_output_requires_force(tmp_path, png_ai):
    src = write(tmp_path, "a.png", png_ai)
    (tmp_path / "a.clean.png").write_bytes(b"keep me")
    main([str(src)])
    assert (tmp_path / "a.clean.png").read_bytes() == b"keep me"
    main(["-f", str(src)])
    assert (tmp_path / "a.clean.png").read_bytes() != b"keep me"


def test_dry_run_writes_nothing(tmp_path, png_ai, capsys):
    src = write(tmp_path, "a.png", png_ai)
    assert main(["-n", str(src)]) == 0
    assert [p.name for p in tmp_path.iterdir()] == ["a.png"]
    out = capsys.readouterr().out
    assert "parameters" in out and "Stable Diffusion" in out


def test_in_place(tmp_path, jpeg_ai):
    src = write(tmp_path, "a.jpg", jpeg_ai)
    assert main(["-i", str(src)]) == 0
    assert b"midjourney" not in src.read_bytes()
    assert [p.name for p in tmp_path.iterdir()] == ["a.jpg"]  # no temp litter


def test_output_dir_recursive_keeps_structure(tmp_path, png_ai, webp_ai):
    (tmp_path / "in" / "sub").mkdir(parents=True)
    write(tmp_path / "in", "a.png", png_ai)
    write(tmp_path / "in" / "sub", "b.webp", webp_ai)
    out = tmp_path / "out"
    assert main(["-r", "-o", str(out), str(tmp_path / "in")]) == 0
    assert (out / "a.png").exists() and (out / "sub" / "b.webp").exists()
    assert (tmp_path / "in" / "a.png").read_bytes() == png_ai


def test_output_dir_same_as_input_refused(tmp_path, png_ai):
    src = write(tmp_path, "a.png", png_ai)
    assert main(["-o", str(tmp_path), str(src)]) == 1
    assert src.read_bytes() == png_ai


def test_bad_file_reports_failure_but_continues(tmp_path, png_ai, capsys):
    bad = write(tmp_path, "bad.png", b"garbage")
    good = write(tmp_path, "good.png", png_ai)
    assert main([str(bad), str(good)]) == 1
    assert (tmp_path / "good.clean.png").exists()
    assert "bad.png" in capsys.readouterr().err


def test_missing_file(tmp_path):
    assert main([str(tmp_path / "nope.png")]) == 1


def test_in_place_and_output_conflict(tmp_path, png_ai):
    src = write(tmp_path, "a.png", png_ai)
    assert main(["-i", "-o", str(tmp_path / "o"), str(src)]) == 2


def test_output_keeps_source_permissions(tmp_path, png_ai):
    import os
    src = write(tmp_path, "a.png", png_ai)
    os.chmod(src, 0o644)
    main([str(src)])
    assert (os.stat(tmp_path / "a.clean.png").st_mode & 0o777) == 0o644
