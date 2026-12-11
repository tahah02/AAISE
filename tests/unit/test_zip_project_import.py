import io
import zipfile
from pathlib import Path

from src.domain.text_utils import extract_project_zip_safely


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_extract_project_zip_unwraps_single_root_and_detects_dotnet(tmp_path: Path):
    raw = _make_zip({
        "MyShopAPI/MyShopAPI.csproj": b"<Project />",
        "MyShopAPI/Program.cs": b"var builder = WebApplication.CreateBuilder(args);",
        "MyShopAPI/Models/Order.cs": b"public class Order {}",
        "MyShopAPI/bin/Debug/app.dll": b"binary",
        "MyShopAPI/.env": b"SECRET=123",
        "MyShopAPI/.git/config": b"git",
        "MyShopAPI/evil.exe": b"mz",
    })
    extracted, detected_fw = extract_project_zip_safely(raw, tmp_path)

    assert detected_fw == "DOTNET_CSHARP"
    assert sorted(extracted) == ["Models/Order.cs", "MyShopAPI.csproj", "Program.cs"]
    assert (tmp_path / "Program.cs").exists()
    assert (tmp_path / "Models" / "Order.cs").exists()
    assert not (tmp_path / ".env").exists()
    assert not (tmp_path / ".git").exists()
    assert not (tmp_path / "evil.exe").exists()


def test_extract_project_zip_blocks_zip_slip_traversal(tmp_path: Path):
    target = tmp_path / "channel-app"
    target.mkdir()
    raw = _make_zip({
        "../../escape.txt": b"pwned",
        "src/main.py": b"from fastapi import FastAPI\napp = FastAPI()",
    })
    extracted, detected_fw = extract_project_zip_safely(raw, target)

    assert detected_fw == "PYTHON_FASTAPI"
    assert extracted == ["src/main.py"]
    assert not (tmp_path.parent / "escape.txt").exists()
    assert not (tmp_path / "escape.txt").exists()
