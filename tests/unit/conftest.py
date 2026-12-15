import importlib.util
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "common"))
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-1234567890ab")
os.environ.setdefault("A2A_TOKEN", "test-a2a-token-0123456789")


def load_service(dirname: str):
    """Nạp services/<dirname>/app.py dưới tên riêng (các thư mục có gạch ngang, đều tên app.py)."""
    name = "svc_" + dirname.replace("-", "_")
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "services" / dirname / "app.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
