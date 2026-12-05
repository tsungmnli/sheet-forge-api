"""모든 app 모듈과 운영 이미지에 들어가는 스크립트가 import되는지 본다(파일 이동 때 놓친 경로를 CI에서 잡는다)."""
import importlib
import pkgutil

import app


def test_all_app_modules_import():
    for m in pkgutil.walk_packages(app.__path__, "app."):
        if not m.name.endswith("__main__"):   # __main__은 import하면 작업자가 실행된다
            importlib.import_module(m.name)


def test_production_scripts_import():
    for name in ("invite", "reset_password", "set_role"):   # Dockerfile이 복사하는 스크립트
        importlib.import_module(f"scripts.{name}")
